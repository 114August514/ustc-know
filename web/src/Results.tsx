import { useState } from "react"
import { Button, Checkbox } from "@mui/material"
import Schedule from "@mui/icons-material/Schedule"
import AttachFile from "@mui/icons-material/AttachFile"
import OpenInNew from "@mui/icons-material/OpenInNew"
import { formatLabel, type Listing } from "./api"
import { deptName, remaining } from "./state"
import { Overview, type StreamProps } from "./Overview"
import { matchCampusSystems } from "./systems"

function Highlight({text, q}: {text: string; q?: string}) {
  const terms = q?.split(/[\s"]+/).filter(Boolean).sort((a,b)=>b.length-a.length).slice(0,12)
  if (!terms?.length) return <>{text}</>
  const pattern = terms.map(t => t.replace(/[.*+?^(){}$|[\]\\]/g, "\\$&")).join("|")
  const parts = text.split(new RegExp("(" + pattern + ")", "igu"))
  return <>{parts.map((s,i) => i % 2 ? <mark key={i}>{s}</mark> : s)}</>
}

export function Results({ctx, rows, view, open, sites, total, sort, filter, clear, multi, select, selected,
    useSelected, showSelected, resetSelection}: StreamProps & {
  total:number; sort:()=>void; filter:(s:string)=>void; clear:()=>void; multi:boolean
  select:(row:Listing)=>void; selected:Listing[]; useSelected:()=>void; showSelected:boolean; resetSelection:()=>void
}) {
  const [hidden,setHidden] = useState(() => {
    try {return localStorage.getItem("ustc-know.v2.hideOverview")==="1"} catch {return false}
  })
  function toggleOverview(value:boolean) {
    setHidden(value)
    try {localStorage.setItem("ustc-know.v2.hideOverview",value?"1":"0")} catch { /* optional */ }
  }
  const sorted = view.sort ?? (view.q ? "relevance" : "newest")
  const orderedFeed = view.topic === "deadlines" || view.topic === "forms"
  const readable = rows.filter(row=>!row.restricted && (row.snippet || row.form))
  const notices = readable.filter(row=>!row.form && !row.newer)
  // Preserve the visible order. Do not summarize a stale edition or an empty
  // template ahead of the notice. Explicit selections always take precedence.
  const ids = showSelected ? selected.map(r=>r.id) : [...new Set((notices.length ? notices : readable).map(r=>r.id))].slice(0,6)
  const filtered = view.source || view.format || view.year || view.dept || view.attachments
  const shortcuts = view.q ? matchCampusSystems(view.q) : []
  return <>
    {shortcuts.length>0 && <nav className="shortcuts" aria-label="常用系统直达">
      {shortcuts.map(l=><a href={l.url} key={l.url} target="_blank" rel="noreferrer">{l.name} <OpenInNew /></a>)}
    </nav>}
    {(!hidden || showSelected) && ids.length>0 &&
      <Overview key={JSON.stringify([ids,showSelected])} {...{ctx,sites,view,open,ids}} rows={showSelected ? selected : rows} selection={showSelected}
        dismiss={()=>showSelected ? resetSelection() : toggleOverview(true)} />}
    <div className="result-tools">
      <span role="status">{filtered ? "符合筛选的 " : "找到 "}{total}{view.topic==="deadlines" ? " 个时间节点" : " 份结果"}</span>
      {hidden && !showSelected && total>0 && <Button onClick={()=>toggleOverview(false)}>展开要点</Button>}
      {!orderedFeed && total>0 && !multi && <Button className="sort" variant="outlined" onClick={sort}>
        {sorted==="newest"?"按最新":"按相关度"}
      </Button>}
      {multi && <Button onClick={resetSelection}>取消</Button>}
      {(total>0 || multi) && <Button disabled={multi && selected.length===0} onClick={useSelected}>
        {multi ? "汇总所选 ("+selected.length+")" : "多选汇总"}
      </Button>}
    </div>
    {!rows.length && <div className="blank" role="status">
      <h2>{total ? "这一页没有结果" : "没有找到匹配的资料"}</h2>
      <p>请尝试简短的关键词，或移除部分筛选条件。</p>
      <Button onClick={clear}>{filtered || total ? "重置筛选与分页" : "浏览全部动态"}</Button>
    </div>}
    {multi && <div className="quiet" role="status">按勾选顺序汇总，最多选择 12 份文档。</div>}
    <ol className="results">
      {rows.map((row,i)=>{
        const site=sites.find(s=>s.source_id===row.source)
        const name=row.name || site?.source_name || row.source
        const dept=deptName(row.department || site?.department_type)
        const checked = selected.some(s=>s.id===row.id)
        return <li key={row.id+":"+i} data-doc={row.id} className={view.doc===row.id ? "hit selected" : "hit"}
          onClick={e=>{
            if (!(e.target as Element).closest("button,input,label,a") && !window.getSelection()?.toString()) open(row.id)
          }}>
          {multi && <label className="select-row"><Checkbox checked={checked} disabled={!checked && selected.length>=12}
            onChange={()=>select(row)} size="small" inputProps={{"aria-label":"选择"+row.title}} /></label>}
          <div className="hit-copy">
            <div className="byline">
              <button className="source text-btn" title={"只看"+name} onClick={()=>filter(row.source)}>
                <span aria-hidden="true">{Array.from(name)[0]}</span>{name}</button>
              {dept && <span>› {dept}</span>}<span>{formatLabel(row.format)}</span>
              <time>{row.published ? "发布于 "+row.published : "日期未注明"}</time>
              {row.restricted && <span>需登录原站</span>}
            </div>
            <div className="hit-line">
              <button className="hit-title text-btn" aria-current={view.doc===row.id ? "true": undefined}
                onClick={()=>open(row.id)}><Highlight text={row.title} q={view.q}/></button>
              {row.deadline && <span className="flag" title="有明确截止时间">报</span>}
              {(row.form || row.formId) && <span className="flag form-flag">表</span>}
              {row.newer && <button className="text-btn newer" onClick={()=>open(row.newer!)}>有较新资料</button>}
            </div>
            {row.deadline && <button className="when text-btn" onClick={()=>open(row.id,row.evidence ?? undefined,"时间节点")}>
              <Schedule />{remaining(row.deadline,ctx.asOf)}（{row.deadline}{row.time ? " "+row.time : ""}）{row.hint}</button>}
            {!row.deadline && row.hint && <span className="quiet">{row.hint}</span>}
            {row.snippet && <p><Highlight text={row.snippet} q={view.q} /></p>}
            {row.formId && <button className="attachment text-btn" onClick={()=>open(row.formId!)}>
              <AttachFile /> 查看相关申请表</button>}
          </div>
        </li>
      })}
    </ol>
  </>
}
