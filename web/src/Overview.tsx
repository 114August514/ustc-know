import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Button, IconButton } from "@mui/material"
import Close from "@mui/icons-material/Close"
import Schedule from "@mui/icons-material/Schedule"
import AutoAwesome from "@mui/icons-material/AutoAwesome"
import { summary, type Context, type Evidence, type Listing, type Source } from "./api"
import { topics, type View } from "./state"
import { Failure, Loading } from "./ui"
import GroupAsk from "./GroupAsk"

export type SelectDoc = (id: string, evidence?: Evidence, label?: string) => void
export type StreamProps = {
  ctx: Context; rows: Listing[]; view: View; sites: Source[]; open: SelectDoc
}

export function Overview({ctx, rows, sites, view, open, ids, selection, dismiss}: StreamProps & {
  ids: string[]; selection: boolean; dismiss: () => void
}) {
  const [more, setMore] = useState(false)
  const result = useQuery({
    queryKey: ["summary", ctx, ids],
    queryFn: ({signal}) => summary(ctx, ids, signal), enabled: ids.length > 0,
  })
  if (result.isPending) return result.fetchStatus === "idle" ? null : <Loading title="正在整理原文" />
  if (result.isError) return <Failure error={result.error} retry={() => void result.refetch()} />
  const scope = ids.map(id => rows.find(r => r.id === id)).filter(r => !!r)
  const points = result.data.flatMap(item => {
    const info = scope.find(r=>r.id === item.document_id)
    const excerpt = info?.evidence || item.evidence[0]
    if (!excerpt) return []
    return [{item, info, excerpt}]
  })
  const dates = scope.filter(r=>r.deadline || r.form || r.formId || r.newer)
  const title = selection ? "所选文档汇总" : view.topic ? "专题结论 · " + topics.find(t=>t[0]===view.topic)?.[2] : "检索结论"
  return <section className="overview" aria-label={title}>
    <header><AutoAwesome /><h2>{title}</h2><span className="meta">{points.length} 份原文依据</span>
      {ctx.demo && <span className="meta demo-mobile">虚构材料</span>}
      <IconButton aria-label="收起要点整理" size="small" onClick={dismiss}><Close /></IconButton>
    </header>
    <ol>{points.slice(0, more ? points.length : 2).map(({item,info,excerpt}, i) => {
      const name = info?.name ?? sites.find(s=>s.source_id===info?.source)?.source_name
      const go = () => open(item.document_id, excerpt, "引用 [" + (i+1) + "]")
      return <li key={item.document_id}>
        <button className="cite" aria-label={"查看引用 ["+(i+1)+"]："+item.title} onClick={go}>{i+1}</button>
        <div><div className="cite-heading">
          <button className="text-btn" onClick={go}>{item.title}</button>
          {name && <span className="meta">{name}</span>}
          {info?.published && <time className="meta">{info.published}</time>}
        </div><p>{excerpt.quote}</p></div>
      </li>
    })}</ol>
    {points.length > 2 && <div className="more">
      <Button variant="outlined" onClick={()=>setMore(!more)} aria-expanded={more}>
        {more ? "收起" : "展开其余 "+(points.length-2)+" 条"}</Button>
    </div>}
    {selection && result.data.filter(item=>!item.evidence.length).map(d=>
      <p className="quiet" key={d.document_id}>《{d.title}》没有可摘录的正文。</p>)}
    {!selection && !points.length && <p className="quiet">当前结果暂无可摘录正文，请核对来源。</p>}
    {dates.length>0 && <details className="events">
      <summary><Schedule /> 时间节点、申请表与新版提醒（{dates.length}）</summary>
      {dates.map(r => <div key={r.id}><button className="text-btn" onClick={()=>open(r.id)}>{r.title}</button>
        <span>{r.deadline && (r.deadline + " " + (r.time || ""))}</span>
        {(r.form || r.formId) && <button className="text-btn" onClick={()=>open(r.formId || r.id)}>查看表格</button>}
        {r.newer && <button className="text-btn" onClick={()=>open(r.newer!)}>查看较新资料</button>}
      </div>)}
    </details>}
    {(selection || ctx.model) && <GroupAsk ctx={ctx} ids={ids} open={open} />}
  </section>
}
