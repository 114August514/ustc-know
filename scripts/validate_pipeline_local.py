"""Run real single-host Kafka/HDFS/Spark/MR/Hive/HBase with isolated state.

No V1 config or service use; all input data and output remain on loopback.
Spark and MR use local execution over actual HDFS. Hive embedded Derby.
"""
from __future__ import annotations
import argparse
import json
import os
import signal
import socket
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from statistics import median
from xml.etree.ElementTree import Element,SubElement,ElementTree

from bench_hbase_local import isolated_config,assert_loopback
from ustc_know.corpus.snapshot import verify_snapshot
from ustc_know.pipeline.batch import kafka_to_hdfs
from ustc_know.pipeline.hbase import RestStore,publish,load_postings
from ustc_know.pipeline.release import release_payload,publish_release
from ustc_know.pipeline.verify_stats import parse_tsv,expected_stats
from ustc_know.retrieval.sqlite import SQLiteRetrieval,verify_index
from ustc_know.retrieval.hbase import HBaseRetrieval
from ustc_know.retrieval.contract import Query

ROOT=Path(__file__).resolve().parents[1]

def xml(path,props):
    e=Element("configuration")
    for k,v in props.items():
        p=SubElement(e,"property");SubElement(p,"name").text=k;SubElement(p,"value").text=str(v)
    ElementTree(e).write(path,encoding="utf-8",xml_declaration=True)

def all_ids(engine,q):
    page=replace(q,limit=100,offset=0)
    ids=set()
    while True:
        result=engine.search(page)
        ids.update(h.document_id for h in result.hits)
        if result.next_offset is None:
            if len(ids)!=result.total:raise ValueError("unstable paging")
            return ids
        page=replace(page,offset=result.next_offset)

def main():
    p=argparse.ArgumentParser()
    p.add_argument("--runtime",type=Path,required=True)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--snapshot",type=Path,action="append",required=True)
    p.add_argument("--indexes",type=Path,required=True)
    p.add_argument("--port-base",type=int,default=29000)
    args=p.parse_args()
    root=args.root.resolve();runtime=args.runtime.resolve();base=args.port_base
    if not root.is_relative_to(ROOT/"data"):raise ValueError("V2 ignored data path required")
    root.mkdir(parents=True,exist_ok=False,mode=0o700)
    os.umask(0o077)
    args.snapshot=[p.resolve() for p in args.snapshot]
    args.indexes=args.indexes.resolve()
    os.chdir(root)
    for port in range(base+1,base+13):
        with socket.socket() as s:s.bind(("127.0.0.1",port))
    hadoop=runtime/"hadoop-3.4.3";kafka=runtime/"kafka_2.13-4.2.2";spark=runtime/"spark-3.5.10-bin-hadoop3"
    hive=runtime/"apache-hive-4.2.0-bin";hbase=runtime/"hbase-2.6.7-hadoop3"
    nn=f"hdfs://127.0.0.1:{base+1}"
    conf=root/"hadoop-conf";conf.mkdir()
    for name in ("tmp","nn","dn","hadoop-logs","hadoop-pids","kafka-logs","hive-scratch","hive-resources"):
        (root/name).mkdir()
    xml(conf/"core-site.xml",{"fs.defaultFS":nn,"hadoop.tmp.dir":root/"tmp"})
    xml(conf/"hdfs-site.xml",{"dfs.replication":1,"dfs.namenode.name.dir":(root/"nn").as_uri(),
        "dfs.datanode.data.dir":(root/"dn").as_uri(),"dfs.namenode.rpc-bind-host":"127.0.0.1",
        "dfs.namenode.http-address":f"127.0.0.1:{base+2}",
        "dfs.datanode.address":f"127.0.0.1:{base+3}","dfs.datanode.http.address":f"127.0.0.1:{base+4}",
        "dfs.datanode.ipc.address":f"127.0.0.1:{base+5}","dfs.datanode.hostname":"127.0.0.1",
        "dfs.namenode.safemode.extension":0,"dfs.permissions.enabled":"true"})
    xml(conf/"mapred-site.xml",{"mapreduce.framework.name":"local","mapreduce.job.reduces":1})
    env={k:v for k,v in os.environ.items() if not k.startswith(("HADOOP_","HBASE_","HIVE_","SPARK_","KAFKA_","YARN_","JAVA_","ZOO_","JMX_","JDK_JAVA_"))}
    env.update(JAVA_HOME="/usr/lib/jvm/java-17-openjdk",HADOOP_HOME=str(hadoop),HADOOP_CONF_DIR=str(conf),
        HADOOP_LOG_DIR=str(root/"hadoop-logs"),HADOOP_PID_DIR=str(root/"hadoop-pids"),HADOOP_HEAPSIZE_MAX="512m",
        HADOOP_CLIENT_OPTS="-Xmx512m",SPARK_LOCAL_IP="127.0.0.1",PYSPARK_PYTHON=os.sys.executable,
        PYTHONPATH=str(ROOT/"src"),PYTHONDONTWRITEBYTECODE="1")
    processes=[];files=[]
    def run(name,cmd,extra=None,timeout=240):
        start=time.perf_counter()
        log=root/(name+".log")
        with log.open("wb") as f:
            subprocess.run([str(x) for x in cmd],env=env if extra is None else {**env,**extra},
                           stdout=f,stderr=subprocess.STDOUT,check=True,timeout=timeout)
        print("STAGE",name,round(time.perf_counter()-start,2),flush=True)
        return log
    def launch(name,cmd,extra=None):
        f=(root/(name+".log")).open("wb");files.append(f)
        proc=subprocess.Popen([str(x) for x in cmd],env=env if extra is None else {**env,**extra},
                              stdout=f,stderr=subprocess.STDOUT,start_new_session=True)
        processes.append(proc);return proc
    def stop(proc):
        if proc.poll() is None:
            try:os.killpg(proc.pid,signal.SIGTERM)
            except ProcessLookupError:pass
        try:proc.wait(timeout=12)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid,signal.SIGKILL);proc.wait()
    def wait(label,fn,timeout=70):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            if fn():
                print("READY",label,flush=True);return
            time.sleep(0.5)
        raise TimeoutError(label)
    def port(n):
        try:
            with socket.create_connection(("127.0.0.1",n),1):return True
        except OSError:return False
    def interrupt(*_):raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,interrupt)
    def hdfs(*a):return [hadoop/"bin/hdfs",*a]
    def spark_cmd(script,*a):
        return [spark/"bin/spark-submit","--master","local[4]","--driver-memory","1g",
                "--conf","spark.ui.enabled=false","--conf","spark.driver.bindAddress=127.0.0.1",
                "--conf","spark.driver.host=127.0.0.1","--conf","spark.sql.shuffle.partitions=8",
                ROOT/"src/ustc_know/pipeline"/script,*a]
    # All Python HDFS calls must inherit isolated config too.
    os.environ.clear()
    os.environ.update(env)
    try:
        run("namenode-format",hdfs("namenode","-format","-nonInteractive"))
        n=launch("namenode",hdfs("namenode"))
        wait("namenode RPC",lambda:port(base+1))
        d=launch("datanode",hdfs("datanode"))
        wait("datanode",lambda:port(base+3))
        run("hdfs-safemode",hdfs("dfsadmin","-safemode","wait"),timeout=90)
        run("hdfs-root",hdfs("dfs","-mkdir","-p","/ustc-v2","/user/hive/warehouse","/tmp"))
        print("HDFS_LISTENERS",assert_loopback([n,d]),flush=True)
        props={
            "process.roles":"broker,controller","node.id":1,"controller.quorum.voters":f"1@127.0.0.1:{base+7}",
            "listeners":f"PLAINTEXT://127.0.0.1:{base+6},CONTROLLER://127.0.0.1:{base+7}",
            "advertised.listeners":f"PLAINTEXT://127.0.0.1:{base+6}","inter.broker.listener.name":"PLAINTEXT",
            "controller.listener.names":"CONTROLLER","listener.security.protocol.map":"CONTROLLER:PLAINTEXT,PLAINTEXT:PLAINTEXT",
            "log.dirs":root/"kafka-data","num.partitions":1,"offsets.topic.replication.factor":1,
            "transaction.state.log.replication.factor":1,"transaction.state.log.min.isr":1,
            "auto.create.topics.enable":"false","group.initial.rebalance.delay.ms":0,
            "message.max.bytes":20971520,"replica.fetch.max.bytes":20971520,
        }
        kconf=root/"kafka.properties";kconf.write_text("".join(f"{k}={v}\n" for k,v in props.items()))
        kenv={"KAFKA_HEAP_OPTS":"-Xms128m -Xmx512m","LOG_DIR":str(root/"kafka-logs"),"KAFKA_JMX_OPTS":"-Djava.rmi.server.hostname=127.0.0.1"}
        storage=kafka/"bin/kafka-storage.sh"
        uuid=subprocess.check_output([str(storage),"random-uuid"],env={**env,**kenv},text=True).strip()
        run("kafka-format",[storage,"format","-t",uuid,"-c",kconf],kenv)
        k=launch("kafka",[kafka/"bin/kafka-server-start.sh",kconf],kenv)
        wait("Kafka",lambda:port(base+6))
        print("KAFKA_LISTENERS",assert_loopback([k]),flush=True)
        jobs=[]
        for snapshot in args.snapshot:
            snapshot=snapshot.resolve();m=verify_snapshot(snapshot)
            start=time.perf_counter()
            r,receipt=kafka_to_hdfs(snapshot,f"127.0.0.1:{base+6}",hadoop/"bin/hdfs")
            print("TRANSFER_OK",r.kind,r.attempt,receipt.count,round(time.perf_counter()-start,2),flush=True)
            jobs.append((snapshot,m,r,receipt))
        stop(k)
        # Real Spark/MR/Hive computation over persisted HDFS data.
        hc=root/"hive-conf";hc.mkdir()
        xml(hc/"hive-site.xml",{"javax.jdo.option.ConnectionURL":f"jdbc:derby:;databaseName={root/'metastore_db'};create=true",
            "javax.jdo.option.ConnectionDriverName":"org.apache.derby.iapi.jdbc.AutoloadedDriver",
            "hive.metastore.warehouse.dir":nn+"/user/hive/warehouse","hive.exec.local.scratchdir":root/"hive-scratch",
            "hive.downloaded.resources.dir":root/"hive-resources","hive.exec.scratchdir":"/tmp/hive-v2",
            "hive.metastore.schema.verification":"true","hive.execution.engine":"mr","hive.exec.mode.local.auto":"true",
            "hive.fetch.task.conversion":"more","hive.server2.webui.port":0,"hive.server2.thrift.bind.host":"127.0.0.1"})
        he={"JAVA_HOME":"/usr/lib/jvm/java-21-openjdk","HIVE_HOME":str(hive),"HIVE_CONF_DIR":str(hc),"HADOOP_HEAPSIZE_MAX":"768m","HADOOP_CLIENT_OPTS":"-Xmx768m --enable-preview -Dorg.jline.terminal.dumb=true"}
        run("hive-schema",[hive/"bin/schematool","-dbType","derby","-initSchema"],he,timeout=180)
        run("hive-jdbc-compile",[Path(he["JAVA_HOME"])/"bin/javac","-d",root,ROOT/"scripts/HiveQuery.java"],he)
        completed=[]
        for snapshot,m,r,receipt in jobs:
            tag=r.kind+"-"+r.attempt[:8];uri=nn+r.hdfs
            run(tag+"-spark",spark_cmd("spark_job.py","--input",uri+"/documents.jsonl","--manifest",snapshot/"manifest.json","--output",uri+"/spark"))
            run(tag+"-mr",[hadoop/"bin/hadoop","jar",hadoop/"share/hadoop/tools/lib/hadoop-streaming-3.4.3.jar",
                "-D","mapreduce.job.reduces=1","-files",ROOT/"src/ustc_know/pipeline/mr_stats.py",
                "-input",uri+"/documents.jsonl","-output",uri+"/mr","-mapper","python3 mr_stats.py map","-reducer","python3 mr_stats.py reduce"])
            sql=(ROOT/"pipelines/hive/analytics.sql").read_text()
            # The identifiers are validated by Run; the URI uses a fixed
            # loopback authority and run-derived path. No arbitrary SQL input.
            sql=sql.replace("${hivevar:table}",r.table).replace("${hivevar:location}",uri+"/spark/documents")
            sqlpath=root/(tag+".sql");sqlpath.write_text(sql)
            hiveout=root/(tag+"-hive.tsv")
            cp=subprocess.check_output([str(hadoop/"bin/hadoop"),"classpath"],env={**env,**he},text=True).strip()
            java=Path(he["JAVA_HOME"])/"bin/java"
            classpath=os.pathsep.join((str(hc),str(conf),str(hive/"lib/*"),str(root),cp))
            packages=("java.net","java.lang","java.lang.reflect","java.io","java.nio","java.util",
                      "java.util.concurrent","java.util.concurrent.atomic","java.time","java.math",
                      "java.text","java.security","sun.nio.ch","jdk.internal.ref")
            cmd=[java,"--enable-preview","--enable-native-access=ALL-UNNAMED","-Xmx768m",
                 *("--add-opens=java.base/"+package+"=ALL-UNNAMED" for package in packages),
                 "-cp",classpath,"HiveQuery",sqlpath]
            with hiveout.open("wb") as out,(root/(tag+"-hive.log")).open("wb") as err:
                proc=subprocess.Popen([str(x) for x in cmd],env={**env,**he},stdin=subprocess.DEVNULL,
                    stdout=out,stderr=err,start_new_session=True)
                processes.append(proc)
                try:
                    if proc.wait(timeout=180)!=0:raise RuntimeError("Hive JDBC failed; see "+tag+"-hive.log")
                finally:
                    stop(proc)
            lines=[l for l in hiveout.read_text().splitlines() if l.strip()]
            ident=f"{r.snapshot_id}\t{m['document_count']}\t{m['document_count']}\t{m['source_count']}"
            if lines.count(ident)!=1:raise ValueError("Hive identity mismatch")
            groups=[l for l in lines if l!=ident]
            if parse_tsv(groups)!=expected_stats(snapshot):raise ValueError("Hive grouping mismatch")
            hiveout.write_text("\n".join(groups)+"\n")
            print("HIVE_OK",tag,len(groups),flush=True)
            log=run(tag+"-verify",spark_cmd("verify_stats.py","--snapshot",snapshot,"--spark-output",uri+"/spark","--mr-output",uri+"/mr","--hive-tsv",hiveout))
            stats=next(json.loads(l) for l in log.read_text().splitlines() if l.startswith('{"snapshot_id"'))
            local=root/(tag+"-postings")
            run(tag+"-download",hdfs("dfs","-get",uri+"/spark/postings",local))
            completed.append((snapshot,m,r,receipt,stats,local))
        # HBase standalone JVM, actual HDFS backing store. Embedded ZooKeeper,
        # one master/regionserver; not multi-host nor YARN.
        hbroot=root/"hbase";hbroot.mkdir()
        hbconf=isolated_config(hbase,hbroot,base+8)
        site=hbconf/"hbase-site.xml"
        from xml.etree.ElementTree import parse
        tree=parse(site)
        for prop in tree.getroot():
            if prop.findtext("name")=="hbase.rootdir":prop.find("value").text=nn+"/ustc-v2/hbase-store"
        tree.write(site,encoding="utf-8",xml_declaration=True)
        (hbconf/"core-site.xml").write_bytes((conf/"core-site.xml").read_bytes())
        (hbconf/"hdfs-site.xml").write_bytes((conf/"hdfs-site.xml").read_bytes())
        henv={"HBASE_CONF_DIR":str(hbconf),"HADOOP_CONF_DIR":str(hbconf),"HBASE_HOME":str(hbase)}
        master=launch("hbase-master",[hbase/"bin/hbase","--config",hbconf,"master","start"],henv)
        wait("HBase master",lambda:port(base+10))
        rest=launch("hbase-rest",[hbase/"bin/hbase","--config",hbconf,"rest","start","-p",str(base+12),"--infoport","-1"],henv)
        endpoint=f"http://127.0.0.1:{base+12}"
        import httpx
        with httpx.Client(timeout=3,trust_env=False) as c:
            def ready():
                try:return c.get(endpoint+"/ustc_v2_smoke_"+"0"*32+"/schema").status_code==404
                except httpx.HTTPError:return False
            wait("HBase REST",ready)
        print("HBASE_LISTENERS",assert_loopback([master,rest]),flush=True)
        commits=[]
        for snapshot,m,r,receipt,stats,local in completed:
            store=RestStore(endpoint,r.table)
            try:
                start=time.perf_counter()
                meta=publish(store,r,snapshot,load_postings(local))
                print("HBASE_PUBLISH_OK",r.kind,meta["row_count"],round(time.perf_counter()-start,2),flush=True)
                idx=args.indexes.resolve()/r.kind/r.snapshot_id/"sqlite-2.sqlite"
                verify_index(idx,m)
                sq=SQLiteRetrieval(idx,r.snapshot_id)
                h=HBaseRetrieval(store,r.snapshot_id)
                qs=[Query(x) for x in ("转专业","保研","培养方案","申请","GPA","图书馆座位","大研","医保报销")]
                qs += [Query("申请",source_id="teach",attachments_only=True),Query("",source_id="cs",sort="newest"),Query('"转专业"')]
                totals=[]
                for q in qs:
                    a,b=all_ids(h,q),all_ids(sq,q)
                    if a!=b:raise ValueError("full live result ID set mismatch")
                    totals.append(len(a))
                if h.sources()!=sq.sources():raise ValueError("source counts mismatch")
                print("LIVE_ID_PARITY",r.kind,len(qs),totals,flush=True)
                if r.kind=="full":
                    # Fixed mix, warm catalogs, no result cache. Measure wall time per request.
                    for workers in (1,4,8):
                        def query(i):
                            q=qs[i%len(qs)];t=time.perf_counter();res=h.search(q)
                            if res.total!=totals[i%len(qs)]:raise ValueError("concurrent result mismatch")
                            return (time.perf_counter()-t)*1000
                        t=time.perf_counter()
                        with ThreadPoolExecutor(max_workers=workers) as pool:times=sorted(pool.map(query,range(88)))
                        elapsed=time.perf_counter()-t
                        print("LOAD",workers,round(88/elapsed,2),round(median(times),2),round(times[83],2),round(times[87],2),flush=True)
                evidence=release_payload(r,m,receipt,stats,meta,{"snapshot_id":r.snapshot_id,"document_count":m["document_count"],"verified":True},
                    {"snapshot_id":r.snapshot_id,"complete_id_sets":True,"queries":len(qs)})
                # Cross-check previous run still accessible before releasing current.
                for old_run,old_meta in commits:
                    previous=RestStore(endpoint,old_run.table)
                    try:
                        if previous.get_many(["commit"]).get("commit")!=old_meta:raise ValueError("previous run changed")
                    finally:previous.close()
                commits.append((r,meta))
                release=publish_release(root/"releases",evidence)
                print("RELEASE_OK",r.kind,release,flush=True)
            finally:store.close()
        print("PIPELINE_OK",len(completed),flush=True)
    finally:
        for proc in reversed(processes):stop(proc)
        for f in files:f.close()

if __name__=="__main__":main()
