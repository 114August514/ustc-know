"""Export a privacy-redacted, deterministic human-review set; never auto-label gold data."""
import argparse,csv,json,random,re
from pathlib import Path
from ustc_know.corpus.snapshot import verify_snapshot
from ustc_know.knowledge.index import Knowledge
from ustc_know.retrieval.sqlite import SQLiteRetrieval

EMAIL=re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
MOBILE=re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
PHONE=re.compile(r"(?<!\d)0\d{2,3}[-－ ]?\d{7,8}(?!\d)")
ID=re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
DATE=re.compile(r"(?:20\d{2}\s*年)?\s*\d{1,2}\s*[月./-]\s*\d{1,2}\s*日?")
ACTION=re.compile(r"报名|申请|申报|提交|上传|报送|缴费|登记|办理|选课|退课|截止")

def redact(value):
    for pattern in (EMAIL,MOBILE,PHONE,ID):value=pattern.sub("[REDACTED]",value)
    return value[:1200]

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--snapshot",type=Path,required=True)
    ap.add_argument("--index",type=Path,required=True)
    ap.add_argument("--knowledge",type=Path,required=True)
    ap.add_argument("--output",type=Path,required=True)
    ap.add_argument("--controls",type=int,default=50)
    args=ap.parse_args()
    if not 0<=args.controls<=500:raise ValueError("controls must be between 0 and 500")
    manifest=verify_snapshot(args.snapshot)
    service=Knowledge(args.knowledge,manifest,SQLiteRetrieval(args.index,manifest["snapshot_id"]))
    records={json.loads(line)["document_id"]:json.loads(line) for line in (args.snapshot/"documents.jsonl").read_text().splitlines()}
    rows=[];rng=random.Random(20261217)
    def add(kind,key,predicted,excerpt,event=None):
        rec=records[key];knowledge=service.rows[key]
        rows.append({"kind":kind,"document_id":key,"source_id":rec["source_id"],"format":rec["format"],
            "title":redact(rec["title"]),"published_date":rec["published_date"],
            "predicted":str(bool(predicted)).lower(),"predicted_date":event.get("date") if event else "",
            "certainty":event.get("certainty") if event else "",
            "audience":event.get("audience") if event else "",
            "evidence_quote":redact(event["evidence"]["quote"]) if event else "",
            "excerpt":redact(excerpt),"ground_truth":"","reviewer_notes":""})
    for key,k in service.rows.items():
        rec=records[key]
        if rec["source_type"]=="restricted":continue
        if k["is_form"]:add("form_candidate",key,True,rec["body"])
        for event in k["deadlines"]:add("deadline_candidate",key,True,event["evidence"]["quote"],event)
    form_controls=[r for r in records.values() if r["source_type"]!="restricted" and r["format"] in {"pdf","doc","docx","xls","xlsx"} and service.rows[r["document_id"]]["parse_status"] in {"complete","partial"} and not service.rows[r["document_id"]]["is_form"]]
    rng.shuffle(form_controls)
    for r in form_controls[:args.controls]:add("form_control",r["document_id"],False,r["body"])
    deadline_controls=[]
    for r in records.values():
        if r["source_type"]=="restricted" or service.rows[r["document_id"]]["deadlines"]:continue
        body=r["body"]
        if DATE.search(body) and ACTION.search(body):deadline_controls.append(r)
    rng.shuffle(deadline_controls)
    for r in deadline_controls[:args.controls]:
        m=DATE.search(r["body"]);start=max(0,m.start()-120);end=min(len(r["body"]),m.end()+160)
        add("deadline_control",r["document_id"],False,r["body"][start:end])
    fields=["kind","document_id","source_id","format","title","published_date","predicted","predicted_date","certainty","audience","evidence_quote","excerpt","ground_truth","reviewer_notes"]
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with args.output.open("w",encoding="utf-8-sig",newline="") as f:
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader();writer.writerows(rows)
    counts={}
    for row in rows:counts[row["kind"]]=counts.get(row["kind"],0)+1
    print(json.dumps({"output":str(args.output),"rows":len(rows),"counts":counts,
        "privacy":"restricted sources excluded; email, phone and ID-number patterns redacted",
        "ground_truth":"blank; human annotation required"},ensure_ascii=False,indent=2))

if __name__=="__main__":main()
