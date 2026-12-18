import { useEffect, useRef, useState } from "react"
import { useMutation } from "@tanstack/react-query"
import { Button } from "@mui/material"
import { askSelection, errorText, readDocument, type Context } from "./api"
import { bodySha256, citationRange } from "./readerUtils"
import { Loading } from "./ui"
import type { SelectDoc } from "./Overview"

const BRIEF = "请按材料分别汇总核心事项、时间和办理要求，标注标题和出处。不要把不同事项的条件混用。"

export default function GroupAsk({ctx, ids, open}: {ctx:Context; ids:string[]; open:SelectDoc}) {
  const [question, setQuestion] = useState("")
  const [expanded, setExpanded] = useState(false)
  const active = useRef<AbortController|null>(null)
  useEffect(()=>()=>active.current?.abort(),[])
  const model = ctx.demo && !!ctx.model
  const answer = useMutation({
    retry:false, gcTime:0, networkMode:"always",
    mutationFn: async ({q, signal, online}: {q:string; signal:AbortSignal; online:boolean}) => {
      const data=await askSelection(ctx,ids,q,signal,online)
      signal.throwIfAborted()
      const titles=new Map<string,string>()
      const docIds=[...new Set(data.evidence.map(e=>e.document_id))]
      await Promise.all(docIds.map(async id=>{
        const doc=await readDocument(ctx,id,signal)
        const sha=await bodySha256(doc.body)
        for(const e of data.evidence.filter(x=>x.document_id===id)) {
          if(!citationRange(doc,sha,e))throw new Error("Invalid citation")
        }
        titles.set(id,doc.title)
      }))
      if (data.claims.some(c=>!c.refs.length || c.refs.some(n=>!Number.isInteger(n) || n<1 || n>data.evidence.length))) {
        throw new Error("Invalid reference")
      }
      signal.throwIfAborted()
      return {data,titles}
    },
    onSettled:()=>{active.current=null},
  })
  const submit = (q:string, online:boolean)=>{
    if (active.current || !q.trim() || (online && !model)) return
    const controller=new AbortController()
    active.current=controller
    setExpanded(true)
    answer.mutate({q:q.trim(),online,signal:controller.signal})
  }
  const result = answer.data
  const payload = result?.data
  return <div className="group-ask">
    <div className="group-choices">
      {model && <Button disabled={answer.isPending} onClick={()=>submit(BRIEF,true)}>AI 深度梳理</Button>}
      <Button aria-expanded={expanded} onClick={()=>setExpanded(!expanded)}>{expanded ? "收起提问":"基于这些资料提问"}</Button>
      <span className="meta">范围为概览中的 {ids.length} 份材料</span>
    </div>
    {model && <p className="quiet">点击 AI 操作即确认仅含虚构演示内容。问题和所选材料的相关原文将发送至 DeepSeek-Flash。</p>}
    {expanded && <>
      <form onSubmit={e=>{e.preventDefault();submit(question,false)}}>
        <input className="group-input" value={question} maxLength={300} readOnly={answer.isPending}
          onChange={e=>{setQuestion(e.target.value);answer.reset()}} aria-label="基于所选资料提问"
          placeholder="比较申请条件、材料或时间" />
        <Button type="submit" disabled={!question.trim()||answer.isPending}>查找原文</Button>
        {model && <Button type="button" variant="contained" disabled={!question.trim()||answer.isPending}
          onClick={()=>submit(question,true)}>AI 提问</Button>}
      </form>
      {answer.isPending && <Loading title="正在核对来源"/>}
      {answer.isError && <p role="alert">{errorText(answer.error)}{answer.variables.online && " 请求可能已发送。"}</p>}
      {result && payload && <div className="group-response" role="status">
        <span className="meta">{payload.mode==="model" ? "AI 整理 · "+payload.model :
          payload.fallback_reason ? "模型暂不可用，已改用本地原文检索" : "原文摘录"}</span>
        {payload.status==="insufficient_evidence" ? <p>所选材料中没有足够的原文依据。</p> :
          payload.mode==="model" ? payload.claims.map((claim,i)=>
            <p key={i}>{claim.text} {claim.refs.map(n=>{
              const e=payload.evidence[n-1]
              return <Button size="small" key={n} title={result.titles.get(e.document_id)+" · 第 "+e.paragraph+" 段"}
                aria-label={"查看答案出处 "+n+" "+result.titles.get(e.document_id)}
                onClick={()=>open(e.document_id,e,"出处 ["+n+"]")}>[{n}]</Button>
            })}</p>) :
            payload.evidence.map((e,i)=><p key={i}>
              <button className="text-btn" onClick={()=>open(e.document_id,e,"出处 ["+(i+1)+"]")}>
                <strong>{result.titles.get(e.document_id)} · 第 {e.paragraph} 段</strong>　{e.quote}
              </button></p>)}
      </div>}
    </>}
  </div>
}
