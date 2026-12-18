import { Button, Tab, Tabs } from "@mui/material"
import Tune from "@mui/icons-material/Tune"
import Close from "@mui/icons-material/Close"
import { departments, deptName, filtered, topics, type View } from "./state"
import { formatLabel, type Source } from "./api"
import type { Go } from "./ui"

export type FiltersProps = { v:View; go:Go; sites:Source[] }
const formats = ["html","pdf","docx","doc","xlsx","xls","pptx","ppt","zip"]
export function Filters({v, go, sites, find, date, expanded, setExpanded}: FiltersProps & {
  find:()=>void; date:string; expanded:boolean; setExpanded:(value:boolean)=>void
}) {
  const change = (patch:Partial<View>) => go(filtered(v,patch))
  const latest = Math.max(Number(date.slice(0,4)), v.year || 0)
  const years = Array.from({length: 10}, (_,i)=>latest-i)
  if (v.year && !years.includes(v.year)) years.push(v.year)
  return <>
    <div className="dept-line"><div className="dept-inner">
      <Tabs value={v.dept || ""} aria-label="按部门筛选" variant="scrollable" scrollButtons="auto" allowScrollButtonsMobile
        onChange={(_,id:string)=>change({dept:id || undefined,source:undefined})}>
        {departments.map(([id,name])=><Tab key={id} label={name} value={id} />)}
      </Tabs>
      <Button className={"filter-toggle"+(expanded?" active":"")} startIcon={<Tune />} aria-controls="filters"
        aria-expanded={expanded} onClick={()=>setExpanded(!expanded)}>筛选工具</Button>
    </div></div>
    {expanded && <div id="filters"><div className="filter-inner">
      <select aria-label="信息来源" value={v.source || ""} onChange={e=>change({source:e.target.value||undefined,dept:undefined})}>
        <option value="">全部院系与部门</option>
        {sites.map(s=><option key={s.source_id} value={s.source_id}>{s.source_name || s.source_id}</option>)}
      </select>
      <select aria-label="文件格式" value={v.format || ""} onChange={e=>change({format:e.target.value || undefined})}>
        <option value="">全部格式</option>{formats.map(f=><option value={f} key={f}>
          {formatLabel(f)}{["pdf","html","zip"].includes(f)?"":" (."+f+")"}</option>)}
      </select>
      <select aria-label="发布年份" value={v.year || ""} onChange={e=>change({year:Number(e.target.value)||undefined})}>
        <option value="">不限年份</option>{years.map(y=><option key={y}>{y}</option>)}
      </select>
      <button aria-pressed={!!v.attachments} onClick={()=>change({attachments:!v.attachments})}>只看附件</button>
      <Button size="small" onClick={find}>查找站点</Button>
    </div></div>}
  </>
}

export function Active({v,go,sites}: FiltersProps) {
  const labels = {
    dept: deptName(v.dept), source: sites.find(s=>s.source_id===v.source)?.source_name || v.source,
    format: v.format && formatLabel(v.format), year:v.year, attachments:v.attachments && "只看附件",
  }
  return <>
    {v.topic && <nav className="topics" aria-label="校园专题">
      {topics.map(([key,label]) => <button key={key} aria-current={key===v.topic?"page":undefined}
        onClick={()=>go(filtered(v,{topic:key,sort:undefined,undated:undefined}))}>{label}</button>)}
    </nav>}
    {v.topic==="deadlines" && <div className="time-tabs">
      <button aria-pressed={!v.undated} onClick={()=>go(filtered(v,{undated:false}))}>近期截止</button>
      <button aria-pressed={!!v.undated} onClick={()=>go(filtered(v,{undated:true}))}>年份待核对</button>
    </div>}
    {Object.values(labels).some(Boolean) && <div className="active-conditions" aria-label="当前筛选">
      {Object.entries(labels).map(([key,label])=>label && <button key={key} aria-label={"移除筛选 "+label}
        onClick={()=>go(filtered(v,{[key]:undefined}))}>{label} <Close /></button>)}
      <Button onClick={()=>go({topic:v.topic,q:v.q,sort:v.sort})}>清除筛选</Button>
    </div>}
  </>
}
