"""Run a disposable loopback-only HBase 2.6 standalone benchmark.

Never use V1 configuration. Explicit local paths; subprocesses always stopped.
"""
import argparse
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import time
import uuid
from collections import Counter
from pathlib import Path
from statistics import median
from xml.etree.ElementTree import Element, SubElement, ElementTree

from ustc_know.corpus.snapshot import verify_snapshot, encoded
from ustc_know.pipeline.batch import Run
from ustc_know.pipeline.hbase import RestStore, publish, load_postings
from ustc_know.retrieval.hbase import HBaseRetrieval
from ustc_know.retrieval.sqlite import SQLiteRetrieval
from ustc_know.retrieval.contract import Query


class MeterStore(RestStore):
    def __init__(self,*args):
        super().__init__(*args)
        self.calls=Counter()
        self.bytes=Counter()

    def request(self,path,method="GET",payload=None,**kwargs):
        self.calls[method]+=1
        if payload is not None:
            self.bytes["put"]+=len(encoded(payload))
        result=super().request(path,method,payload,**kwargs)
        if result is not None:
            self.bytes["get"]+=len(encoded(result))
        return result

    def get_many(self,keys):
        keys=list(keys)
        self.calls["doc_rows"]+=sum(k.startswith("d_") for k in keys)
        return super().get_many(keys)


def isolated_config(runtime,root,base):
    conf=root/"conf";conf.mkdir()
    for name in ("log4j2.properties","hadoop-metrics2-hbase.properties"):
        shutil.copyfile(runtime/"conf"/name,conf/name)
    props={
        "hbase.cluster.distributed":"false","hbase.localcluster.assign.random.ports":"false",
        "hbase.rootdir":(root/"store").as_uri(),"hbase.tmp.dir":str(root/"tmp"),
        "hbase.zookeeper.property.dataDir":str(root/"zk"),"hbase.zookeeper.quorum":"127.0.0.1",
        "hbase.zookeeper.property.clientPort":str(base+1),
        "hbase.zookeeper.property.clientPortAddress":"127.0.0.1",
        "hbase.master.hostname":"127.0.0.1","hbase.master.ipc.address":"127.0.0.1",
        "hbase.master.port":str(base+2),"hbase.master.info.port":"-1",
        "hbase.regionserver.hostname":"127.0.0.1","hbase.regionserver.ipc.address":"127.0.0.1",
        "hbase.regionserver.port":str(base+3),"hbase.regionserver.info.port":"-1",
        "hbase.rest.host":"127.0.0.1","hbase.rest.port":str(base+4),"hbase.rest.info.port":"-1",
        "hbase.unsafe.stream.capability.enforce":"false","hbase.wal.provider":"filesystem",
        "hbase.client.retries.number":"3","hbase.client.operation.timeout":"30000",
        "hbase.master.wait.on.regionservers.mintostart":"1",
        "hbase.regionserver.handler.count":"16",
        "hbase.rest.threads.max":"32",
    }
    xml=Element("configuration")
    for k,v in props.items():
        prop=SubElement(xml,"property");SubElement(prop,"name").text=k;SubElement(prop,"value").text=v
    ElementTree(xml).write(conf/"hbase-site.xml",encoding="utf-8",xml_declaration=True)
    (conf/"core-site.xml").write_text("<configuration><property><name>fs.defaultFS</name><value>file:///</value></property></configuration>")
    (root/"logs").mkdir()
    (root/"pids").mkdir()
    (root/"tmp").mkdir()
    opens=" ".join("--add-opens=java.base/"+p+"=ALL-UNNAMED" for p in
                  ("java.lang","java.lang.reflect","java.io","java.nio","java.util","java.util.concurrent","sun.nio.ch"))
    (conf/"hbase-env.sh").write_text(
        'export HBASE_MANAGES_ZK=true\nexport HBASE_DISABLE_HADOOP_CLASSPATH_LOOKUP=true\n'
        +'export HBASE_HEAPSIZE=1024M\n'
        +f'export HBASE_OPTS="{opens} -Djava.io.tmpdir={root}/tmp"\n'
        +'export HBASE_MASTER_OPTS="-Xms256m -Xmx1024m"\nexport HBASE_REST_OPTS="-Xms128m -Xmx512m"\n'
        +f'export HBASE_LOG_DIR="{root}/logs"\nexport HBASE_PID_DIR="{root}/pids"\n')
    return conf


def assert_loopback(processes):
    # Reject any TCP listener owned by our process groups that is not local.
    groups={p.pid for p in processes}
    ps=subprocess.check_output(["ps","-eo","pid=,pgid="],text=True)
    pids={int(pid) for line in ps.splitlines() for pid,pgid in [line.split()] if int(pgid) in groups}
    lines=subprocess.check_output(["ss","-ltnpH"],text=True).splitlines()
    seen=[]
    for line in lines:
        if not any(int(pid) in pids for pid in re.findall(r"pid=(\d+)",line)):
            continue
        host=line.split()[3].rsplit(":",1)[0].strip("[]")
        if host not in {"127.0.0.1","::1","::ffff:127.0.0.1"}:
            raise RuntimeError("non-loopback HBase listener; refuse corpus load: "+host)
        seen.append(line.split()[3])
    if not seen:
        raise RuntimeError("cannot verify HBase listener ownership")
    return seen


def main():
    p=argparse.ArgumentParser()
    p.add_argument("--runtime",type=Path,required=True)
    p.add_argument("--root",type=Path,required=True)
    p.add_argument("--snapshot",type=Path,required=True)
    p.add_argument("--postings",type=Path,required=True)
    p.add_argument("--index",type=Path,required=True)
    p.add_argument("--port-base",type=int,default=28080)
    p.add_argument("--ir-queries",type=Path)
    p.add_argument("--ir-qrels",type=Path)
    p.add_argument("--ir-metadata",type=Path)
    p.add_argument("--ir-run-out",type=Path)
    p.add_argument("--ir-report-out",type=Path)
    p.add_argument("--extra-query",action="append",default=[],
                   help="Additional plain-text query to include in complete SQLite/HBase candidate-ID parity checks")
    args=p.parse_args()
    ir_args=(args.ir_queries,args.ir_qrels,args.ir_metadata,args.ir_run_out,args.ir_report_out)
    if any(ir_args) and not all(ir_args):
        p.error("all five --ir-* arguments are required together")
    runtime=args.runtime.resolve();root=args.root.resolve();base=args.port_base
    # Create fresh directory; refuse existing path.
    root.mkdir(parents=True,exist_ok=False,mode=0o700)
    for port in range(base+1,base+5):
        with socket.socket() as s:s.bind(("127.0.0.1",port))
    conf=isolated_config(runtime,root,base)
    env=os.environ.copy()
    for k in ("HBASE_ENV_INIT","HBASE_CONF_DIR","HBASE_HOME","HADOOP_CONF_DIR","HADOOP_HOME","HBASE_OPTS","HBASE_MASTER_OPTS","HBASE_REST_OPTS","HBASE_CLASSPATH","HBASE_LOG_DIR","HBASE_PID_DIR"):
        env.pop(k,None)
    env["HBASE_CONF_DIR"]=str(conf);env["HADOOP_CONF_DIR"]=str(conf)
    env["HBASE_HOME"]=str(runtime)
    env["JAVA_HOME"]="/usr/lib/jvm/java-17-openjdk"
    processes=[]
    files=[]
    def launch(name,*cmd):
        f=(root/(name+".log")).open("wb");files.append(f)
        process=subprocess.Popen([str(runtime/"bin/hbase"),"--config",str(conf),*cmd],env=env,stdout=f,stderr=subprocess.STDOUT,start_new_session=True,cwd=root)
        processes.append(process)
        return process
    def stop(*_):
        raise KeyboardInterrupt
    signal.signal(signal.SIGTERM,stop)
    try:
        master=launch("master","master","start")
        endpoint=f"http://127.0.0.1:{base+4}"
        deadline=time.monotonic()+50
        while time.monotonic()<deadline:
            if master.poll() is not None:raise RuntimeError("HBase master exited")
            try:
                with socket.create_connection(("127.0.0.1",base+2),1):break
            except OSError:time.sleep(0.5)
        else:raise TimeoutError("HBase master startup")
        rest=launch("rest","rest","start","-p",str(base+4),"--infoport","-1")
        import httpx
        with httpx.Client(timeout=2,trust_env=False) as client:
            deadline=time.monotonic()+50
            while time.monotonic()<deadline:
                if any(x.poll() is not None for x in processes):raise RuntimeError("HBase process exited")
                try:
                    res=client.get(endpoint+"/ustc_v2_smoke_"+("0"*32)+"/schema")
                    if res.status_code==404:break
                except httpx.HTTPError:pass
                time.sleep(0.5)
            else:raise TimeoutError("HBase REST startup")
        print("LISTENERS",assert_loopback(processes),flush=True)
        probe=RestStore(endpoint,"ustc_v2_smoke_"+uuid.uuid4().hex)
        try:
            probe.create()
            probe.put_many({"probe":{"ok":True}})
            if probe.get_many(["probe"])!={"probe":{"ok":True}}:raise RuntimeError("REST probe failed")
        finally:probe.close()
        print("REST_PROBE_OK",flush=True)
        m=verify_snapshot(args.snapshot);run=Run.new(m);store=MeterStore(endpoint,run.table)
        try:
            start=time.perf_counter()
            meta=publish(store,run,args.snapshot,load_postings(args.postings))
            print("LIVE_PUBLISH",json.dumps({k:meta[k] for k in ("term_count","posting_count","row_count","inline_term_count")}),"seconds",round(time.perf_counter()-start,2),"calls",dict(store.calls),"bytes",dict(store.bytes),flush=True)
            h=HBaseRetrieval(store,args.snapshot.name)
            sq=SQLiteRetrieval(args.index,args.snapshot.name)
            queries=[Query("转专业"),Query("保研"),Query("培养方案"),Query("申请",source_id="teach",attachments_only=True),Query("GPA"),Query("图书馆座位"),Query("",source_id="cs",sort="newest"),Query("申请")]
            queries.extend(Query(text) for text in args.extra_query)
            for q in queries:
                expected=sq.search(q).total;ms=[]
                for i in range(4):
                    old=store.calls.copy();start=time.perf_counter();res=h.search(q);elapsed=(time.perf_counter()-start)*1000
                    if res.total!=expected:raise ValueError("query total mismatch")
                    if i==0:print("LIVE_FIRST",q.text or "<browse>",q.source_id,res.total,round(elapsed,2),"ms",dict(store.calls-old),flush=True)
                    else:ms.append(elapsed)
                print("LIVE_WARM",q.text or "<browse>",round(median(ms),2),"ms",dict(store.calls-old),
                      "cache",h.cache_info(),flush=True)
            # Compare the complete ID sets, not just counts, for the
            # representative workload (ranking may differ by backend).
            from dataclasses import replace
            def all_ids(engine,query):
                page=replace(query,limit=100,offset=0)
                ids=set()
                while True:
                    result=engine.search(page)
                    ids.update(hit.document_id for hit in result.hits)
                    if result.next_offset is None:
                        if len(ids)!=result.total:raise ValueError("unstable paging")
                        return ids
                    page=replace(page,offset=result.next_offset)
            for q in queries:
                if all_ids(h,q)!=all_ids(sq,q):raise ValueError("complete ID set mismatch")
            print("LIVE_HBASE_OK",flush=True)
            if args.ir_queries:
                from ustc_know.evaluation.ir import read_queries,evaluate,compare_candidate_sets
                dataset=json.loads(args.ir_metadata.read_text(encoding="utf-8"))
                if dataset.get("snapshot_id")!=m["snapshot_id"] or dataset.get("corpus_sha256")!=m["corpus_sha256"]:
                    raise ValueError("IR dataset/snapshot mismatch")
                ir_queries=read_queries(args.ir_queries,strict_design=True)
                parity=compare_candidate_sets(sq,h,ir_queries,page_size=100)
                print("LIVE_IR_CANDIDATE_PARITY",json.dumps(parity,sort_keys=True),flush=True)
                args.ir_run_out.parent.mkdir(parents=True,exist_ok=True)
                args.ir_report_out.parent.mkdir(parents=True,exist_ok=True)
                report=evaluate(h,snapshot_id=m["snapshot_id"],backend="hbase",
                    queries=ir_queries,qrels_path=args.ir_qrels,run_path=args.ir_run_out,
                    report_path=args.ir_report_out,tag="hbase_native",top_k=50,
                    judgment_type=dataset["judgment_type"],strict_design=True)
                report["dataset_id"]=dataset["dataset_id"]
                report["corpus_sha256"]=m["corpus_sha256"]
                report["candidate_set_parity"]=parity
                args.ir_report_out.write_text(json.dumps(report,ensure_ascii=False,indent=2,sort_keys=True)+"\n",encoding="utf-8")
                print("LIVE_IR_REPORT",json.dumps(report,ensure_ascii=False,sort_keys=True),flush=True)
        finally:store.close()
    finally:
        for proc in reversed(processes):
            if proc.poll() is None:
                try:os.killpg(proc.pid,signal.SIGTERM)
                except ProcessLookupError:pass
        for proc in reversed(processes):
            try:proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                try:os.killpg(proc.pid,signal.SIGKILL)
                except ProcessLookupError:pass
                proc.wait()
        for f in files:f.close()


if __name__=="__main__":main()
