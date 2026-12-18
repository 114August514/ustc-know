import { StrictMode, useEffect, useRef, useState } from "react"
import { createRoot } from "react-dom/client"
import { createRootRoute, createRouter, RouterProvider } from "@tanstack/react-router"
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query"
import { Button, StyledEngineProvider, ThemeProvider, createTheme } from "@mui/material"
import { APP_NAME, health, list, sources, type Anchor, type Context, type Source } from "./api"
import { filtered, localHistory, PAGE, parseView, type View } from "./state"
import { Brand, Failure, HISTORY, Home, Loading, SearchBox, SystemsButton, SystemsDialog, type Go } from "./ui"
import { Active, Filters } from "./Filters"
import { Results } from "./Results"
import type { SelectDoc } from "./Overview"
import Reader from "./Reader"
import "./theme.css"

const root = createRootRoute({validateSearch: parseView, component: App})
const router = createRouter({routeTree:root})
declare module "@tanstack/react-router" { interface Register {router: typeof router} }
const queries = new QueryClient({defaultOptions:{queries:{
  retry:false, refetchOnWindowFocus:false, staleTime:60_000,
}}})
const style = getComputedStyle(document.documentElement)
const theme = createTheme({
  palette: {primary: {main: style.getPropertyValue("--md-sys-color-primary").trim()}},
  typography: {fontFamily:"var(--ustc-font-sans)",button:{textTransform:"none",letterSpacing:0}},
  components: {
    MuiButton: {defaultProps: {disableElevation:true}},
    MuiTab: {styleOverrides: {root:{textTransform:"none",letterSpacing:0}}},
  },
})

function App() {
  const view = root.useSearch()
  const navigate = root.useNavigate()
  const [tab,setTab] = useState<number|null>(null)
  const [expanded,setExpanded] = useState(false)
  const status = useQuery({queryKey:["health"], queryFn:({signal})=>health(signal)})
  const context = status.data
  const sites = useQuery({queryKey:["sources",context], enabled:!!context,
    queryFn:({signal})=>sources(context!,signal)})
  const home = !view.q && !view.topic && !view.doc && !view.source && !view.dept
  useEffect(()=>{if(home)setExpanded(false)},[home])
  const go:Go = (next,replace=false) => {
    const bound = context && Object.values(next).some(Boolean)
      ? {...next, snapshot:context.snapshot_id, backend:context.backend} : next
    void navigate({to:"/",search:parseView(bound),replace,resetScroll:false})
  }
  function search(q:string) {
    if(q) {
      try {localStorage.setItem(HISTORY, JSON.stringify([q,...localHistory(HISTORY).filter(s=>s!==q)].slice(0,6)))} catch { /* optional */ }
    }
    go(filtered(view,{q:q||undefined,topic:q?undefined:"all",sort:undefined,undated:undefined}))
  }
  useEffect(()=>{
    document.title = view.q ? view.q + " - " + APP_NAME : APP_NAME
  },[view.q])
  useEffect(()=>{
    function key(e:KeyboardEvent) {
      if(e.key!=="/" || e.ctrlKey || e.metaKey || e.altKey || tab!==null || e.isComposing ||
         (e.target as HTMLElement)?.closest("input,select,textarea,[contenteditable]")) return
      const box = document.querySelector<HTMLInputElement>("#query")
      if(box?.getClientRects().length){ e.preventDefault(); box.focus(); box.select() }
    }
    window.addEventListener("keydown",key)
    return ()=>window.removeEventListener("keydown",key)
  },[tab])

  if (status.isError) return <main className="entry-state"><Brand go={go}/>
    <Failure error={status.error} retry={()=>void status.refetch()} /></main>
  if (!context) return <Loading title="正在连接文档服务" />
  if ((view.snapshot && context.snapshot_id!==view.snapshot) || (view.backend && context.backend!==view.backend))
    return <main className="entry-state"><h1>资料版本已更新</h1>
      <p>原链接属于其他资料版本，请重新检索后打开。</p><Button onClick={()=>go({},true)}>回到首页</Button></main>
  const allSources = sites.data || []
  const systems = () => setTab(0)
  const {doc,offset,...scope} = view
  return <>
    {home ? <Home go={go} search={search} open={systems}>
      {sites.isError ? <Failure error={sites.error} retry={()=>void sites.refetch()}/> :
        <button className="text-btn footer-trigger" title="查看索引与引擎状态" onClick={()=>setTab(2)}>
          {context.demo ? "课程演示 · 虚构材料 · " : ""}{sites.data ? "已收录 "+sites.data.length+" 个来源" : "读取来源中"}
          {context.demo && " · "+context.asOf}
        </button>}
    </Home> : <Workspace key={JSON.stringify([context,scope])} view={view} ctx={context} sites={allSources}
      go={go} search={search} systems={systems} showSites={()=>setTab(1)} dialog={tab!==null}
      expanded={expanded} setExpanded={setExpanded} />}
    <SystemsDialog context={context} sources={allSources} tab={tab} setTab={setTab}
      choose={source=>{setTab(null);go(filtered(view,{source,dept:undefined,topic:home?"all":view.topic}))}} />
  </>
}

function Workspace({view:v,ctx,go,sites,search,systems,showSites,dialog,expanded,setExpanded}:{
  view:View; ctx:Context; go:Go; sites:Source[]; search:(q:string)=>void
  systems:()=>void; showSites:()=>void; dialog:boolean
  expanded:boolean; setExpanded:(value:boolean)=>void
}) {
  const {doc,...request} = v
  const [wide,setWide]=useState(false)
  const [mark,setMark]=useState<Anchor>()
  const [selected,pick]=useState<string[]>([])
  const [multi,setMulti]=useState(false)
  const [showSelected,show]=useState(false)
  const listRef=useRef<HTMLDivElement>(null)
  const previous=useRef<HTMLElement|null>(null)
  const result=useQuery({queryKey:["list",ctx,request], queryFn:({signal})=>list(ctx,request,signal)})
  const rows=result.data?.items || []
  const offset=v.offset ?? 0
  const full=!!doc && wide
  const split=!!doc && !wide

  const open:SelectDoc = (id,evidence,label) => {
    const active = document.activeElement
    if(active instanceof HTMLElement && listRef.current?.contains(active)) previous.current=active
    setMark(evidence ? {evidence,label:label || "原文依据",nonce:performance.now()} : undefined)
    go({...v,doc:id})
  }
  function close() {
    go({...v,doc:undefined},true)
  }
  useEffect(()=>{
    if(!doc) {
      setWide(false)
      setMark(undefined)
      previous.current?.focus({preventScroll:true})
    } else {
      setMark(old=>old?.evidence.document_id===doc?old:undefined)
    }
  },[doc])
  useEffect(()=>{ listRef.current?.scrollTo(0,0) },[offset])
  useEffect(()=>{
    const id=doc
    // When jumping from an answer, keep the question and its other citations in view.
    if (id && !full && !mark) listRef.current?.querySelector<HTMLElement>('[data-doc="'+id+'"]')?.scrollIntoView({block:"nearest"})
  },[doc,full,result.data,mark])
  useEffect(()=>{
    function key(e:KeyboardEvent) {
      if (e.defaultPrevented || e.isComposing || dialog || e.ctrlKey || e.altKey || e.metaKey ||
          (e.target as HTMLElement)?.closest("input,textarea,select,[contenteditable]")) return
      if (e.key==="Escape" && doc) {e.preventDefault(); if (wide) setWide(false); else close()}
      if ((e.key==="j"||e.key==="k") && rows.length) {
        e.preventDefault()
        const ids=[...new Set(rows.map(r=>r.id))]
        const current=doc ? ids.indexOf(doc) : -1
        const next=e.key==="j"? (current+1)%ids.length : current<=0 ? ids.length-1 : current-1
        open(ids[next])
      }
    }
    window.addEventListener("keydown",key)
    return ()=>window.removeEventListener("keydown",key)
  })
  const resetSelection=()=>{pick([]); setMulti(false); show(false)}
  const changePage=(page:number)=>go({...request,offset:page || undefined})
  return <div className={"workspace-shell"+(doc?" has-inspector":"")+(split?" has-split":"")}>
    <header className="topbar">
      <div className="topbar-inner">
        <Brand go={go} />
        <SearchBox initial={v.q||""} search={search} />
        <div className="topbar-right">
          {ctx.demo && <span className="demo-note">虚构演示</span>}<SystemsButton open={systems}/>
        </div>
      </div>
      <Filters {...{v,go,sites,expanded,setExpanded}} find={showSites} date={ctx.asOf} />
    </header>
    <main className={"workspace-body"+(split?" split":"")}>
      <div ref={listRef} className={"results-scroll"+(doc?" mobile-hidden":"")} hidden={full}>
        <div className="results-track"><div className="results-column">
          <h1 className="sr-only">{v.q || "校内资料"}的检索结果</h1>
          <Active {...{v,go,sites}} />
          {result.isPending ? <Loading /> : result.isError
            ? <Failure error={result.error} retry={()=>void result.refetch()}/>
            : <Results ctx={ctx} view={v} sites={sites} open={open} rows={rows} total={result.data.total}
                sort={()=>go(filtered(v,{sort:(v.sort || (v.q ? "relevance":"newest"))==="relevance"?"newest":"relevance"}))}
                filter={s=>go(filtered(v,{source:s,dept:undefined}))}
                clear={()=>go(v.dept||v.source||v.format||v.attachments||v.year||offset ? {q:v.q,topic:v.topic} : {topic:"all"})}
                multi={multi} selected={selected} showSelected={showSelected} resetSelection={resetSelection}
                select={id=>{show(false);pick(items=>items.includes(id)?items.filter(i=>i!==id):[...items,id].slice(0,12))}}
                useSelected={()=>{if(!multi) setMulti(true); else {show(true);listRef.current?.scrollTo(0,0)}}} />}
          {result.data && (offset>0 || result.data.next!==null) && <nav className="paging" aria-label="检索分页">
            <Button disabled={!offset} onClick={()=>changePage(Math.max(0,offset-PAGE))}>上一页</Button>
            <span>第 {Math.floor(offset/PAGE)+1} 页</span>
            <Button disabled={result.data.next===null} onClick={()=>changePage(result.data.next!)}>下一页</Button>
          </nav>}
        </div></div>
      </div>
      {doc && <div className="reader-slot">
        <Reader key={doc} id={doc} context={ctx} query={v.q||""} wide={wide} onWide={()=>setWide(!wide)}
          anchor={mark?.evidence.document_id===doc?mark:undefined} onClose={close}
          onOpen={id=>open(id)} onClearAnchor={()=>setMark(undefined)} />
      </div>}
    </main>
  </div>
}

createRoot(document.getElementById("root")!).render(
  <StrictMode><StyledEngineProvider injectFirst><ThemeProvider theme={theme}>
    <QueryClientProvider client={queries}><RouterProvider router={router}/></QueryClientProvider>
  </ThemeProvider></StyledEngineProvider></StrictMode>
)
