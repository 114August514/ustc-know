import { useLayoutEffect, useEffect, useRef, useState, Suspense, lazy } from "react"
import { useQuery } from "@tanstack/react-query"
import { Button, IconButton, useMediaQuery } from "@mui/material"
import ArrowBack from "@mui/icons-material/ArrowBack"
import ForumOutlined from "@mui/icons-material/ForumOutlined"
import Close from "@mui/icons-material/Close"
import { viewLabel, pageSources, list, type Anchor, type Context, type Listing, type Source } from "./api"
import { filtered, PAGE, toggleRow, type View } from "./state"
import { Brand, Failure, Loading, SearchBox, SystemsButton, type Go } from "./ui"
import { Active, Filters } from "./Filters"
import { Results } from "./Results"
import { Overview, type SelectDoc } from "./Overview"

const Reader = lazy(() => import("./Reader"))

export default function Workspace({
  view: v,
  ctx,
  go,
  sites,
  search,
  systems,
  showSites,
  dialog,
  expanded,
  setExpanded,
}: {
  view: View
  ctx: Context
  go: Go
  sites: Source[]
  search: (q: string) => void
  systems: () => void
  showSites: () => void
  dialog: boolean
  expanded: boolean
  setExpanded: (value: boolean) => void
}) {
  const { doc, backend, snapshot, ...request } = v
  const [wide, setWide] = useState(false)
  const [unavailable, setUnavailable] = useState<string>()
  const [mark, setMark] = useState<Anchor>()
  const [selected, pick] = useState<Listing[]>([])
  const [assistTarget, attach] = useState<HTMLDivElement | null>(null)
  const [askGroup, setGroup] = useState(false)
  const [mobileAsk, setMobileAsk] = useState(false)
  const small = useMediaQuery("(max-width: 959px)")
  const listRef = useRef<HTMLDivElement>(null)
  const previous = useRef<HTMLElement | null>(null)
  const mobileBack = useRef<HTMLButtonElement | null>(null)
  const mobileOpener = useRef<HTMLElement | null>(null)
  const wasAsking = useRef(false)
  const result = useQuery({
    queryKey: ["list", ctx, request],
    queryFn: ({ signal }) => list(ctx, request, signal),
  })
  const rows = result.data?.items || []
  const offset = v.offset ?? 0
  const manual = selected.length > 0
  const scope = manual ? selected : pageSources(rows)
  const groupName = (manual ? "已选" : "本页") + " " + scope.length + " 份"
  const support = doc ? unavailable !== doc : scope.length > 0
  const assistantVisible = support && (small ? mobileAsk : !wide)
  const readingGroup = !doc || (askGroup && scope.length > 0)
  const open: SelectDoc = (id, evidence, label) => {
    const active = document.activeElement
    if (!doc && active instanceof HTMLElement && active !== document.body) {
      previous.current = small && mobileAsk ? mobileOpener.current : active
    }
    setMobileAsk(false)
    setGroup(false)
    setMark(evidence ? { evidence, label: label || "原文依据", nonce: performance.now() } : undefined)
    go({ ...v, doc: id })
  }
  const fromGroup: SelectDoc = (id, evidence, label) => {
    open(id, evidence, label)
    setGroup(true)
  }
  function close() {
    setMobileAsk(false)
    go({ ...v, doc: undefined }, true)
  }
  useEffect(() => {
    if (!doc) {
      setMark(undefined)
      previous.current?.focus({ preventScroll: true })
    } else {
      setMark((old) => (old?.evidence.document_id === doc ? old : undefined))
    }
  }, [doc])
  useLayoutEffect(() => {
    if (small && assistantVisible && !wasAsking.current) mobileBack.current?.focus({ preventScroll: true })
    if (small && !assistantVisible && wasAsking.current && mobileOpener.current?.getClientRects().length) {
      mobileOpener.current.focus({ preventScroll: true })
    }
    wasAsking.current = small && assistantVisible
  }, [small, assistantVisible])
  useEffect(() => {
    listRef.current?.scrollTo(0, 0)
  }, [offset])
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        e.defaultPrevented ||
        e.isComposing ||
        dialog ||
        expanded ||
        document.querySelector('[role="menu"]') ||
        e.ctrlKey ||
        e.altKey ||
        e.metaKey ||
        (e.target as HTMLElement)?.closest("input,textarea,select,[contenteditable]")
      )
        return
      if (e.key === "Escape") {
        if (small && mobileAsk) setMobileAsk(false)
        else if (doc && wide && !small) setWide(false)
        else if (doc) close()
        else return
        e.preventDefault()
      }
      if ((e.key === "j" || e.key === "k") && rows.length) {
        e.preventDefault()
        const ids = [...new Set(rows.map((r) => r.id))]
        const current = doc ? ids.indexOf(doc) : -1
        const next = e.key === "j" ? (current + 1) % ids.length : current <= 0 ? ids.length - 1 : current - 1
        open(ids[next])
      }
    }
    window.addEventListener("keydown", key)
    return () => window.removeEventListener("keydown", key)
  })
  const changePage = (page: number) => go({ ...request, offset: page || undefined })
  function clearPosition() {
    setMark(undefined)
  }
  function resetSelection() {
    clearPosition()
    pick([])
  }
  const select = (row: Listing) => {
    clearPosition()
    setWide(false)
    pick((items) => toggleRow(items, row))
  }
  const ask = (group: boolean) => {
    if (small && !assistantVisible && document.activeElement instanceof HTMLElement) {
      mobileOpener.current = document.activeElement
    }
    if (group !== readingGroup) clearPosition()
    setGroup(group)
    setMobileAsk(true)
    setWide(false)
  }
  const scopeButtons = doc ? (
    <>
      <Button aria-pressed={assistantVisible && !readingGroup} onClick={() => ask(false)}>
        问本文
      </Button>
      {scope.length > 0 && (
        <Button aria-pressed={assistantVisible && readingGroup} onClick={() => ask(true)}>
          {groupName}
        </Button>
      )}
    </>
  ) : (
    <Button aria-pressed={assistantVisible} onClick={() => ask(true)}>
      {manual ? "问已选 " + scope.length + " 份" : "资料助手"}
    </Button>
  )
  return (
    <div className={"workspace-shell" + (doc ? " has-inspector" : "")}>
      <header className="topbar">
        {(!small || (!doc && !assistantVisible)) && (
          <div className="topbar-inner">
            <Brand go={go} />
            <SearchBox initial={v.q || ""} search={search} />
            <div className="topbar-right">
              {viewLabel(ctx) && <span className="demo-note">{viewLabel(ctx)}</span>}
              {!small && wide && !doc && support && (
                <Button startIcon={<ForumOutlined />} onClick={() => ask(true)}>
                  资料助手
                </Button>
              )}
              <SystemsButton open={systems} />
            </div>
          </div>
        )}
        {!doc && (!small || !assistantVisible) && (
          <Filters {...{ v, go, sites, expanded, setExpanded }} find={showSites} date={ctx.asOf} />
        )}
        {small && (doc || assistantVisible) && (
          <nav className="pane-mobile" aria-label="切换视图">
            <Button
              ref={mobileBack}
              startIcon={<ArrowBack />}
              onClick={() => (assistantVisible ? setMobileAsk(false) : close())}
            >
              {doc && assistantVisible ? "返回文档" : "返回结果"}
            </Button>
            {doc ? support && scopeButtons : <strong>资料助手</strong>}
            {viewLabel(ctx) && assistantVisible && <span className="demo-note">{viewLabel(ctx)}</span>}
          </nav>
        )}
      </header>
      <main className={"workspace-body" + (assistantVisible && !small ? " split" : "")}>
        <div ref={listRef} className="results-scroll" hidden={!!doc || (small && assistantVisible)}>
          <div className="results-column">
            <h1 className="sr-only">{v.q || "校内资料"}的检索结果</h1>
            <Active {...{ v, go, sites }} />
            {result.isPending ? (
              <Loading />
            ) : result.isError ? (
              <Failure error={result.error} retry={() => void result.refetch()} />
            ) : (
              <Results
                ctx={ctx}
                view={v}
                sites={sites}
                open={open}
                rows={rows}
                total={result.data.total}
                sort={() =>
                  go(
                    filtered(v, {
                      sort: (v.sort || (v.q ? "relevance" : "newest")) === "relevance" ? "newest" : "relevance",
                    }),
                  )
                }
                filter={(s) => go(filtered(v, { source: s, dept: undefined }))}
                clear={() =>
                  go(
                    v.dept || v.source || v.format || v.attachments || v.year || offset || v.undated
                      ? { q: v.q, topic: v.topic }
                      : { topic: "all" },
                  )
                }
                {...{ select, selected, resetSelection, assistantVisible }}
                small={small}
                showAssistant={small && support ? () => ask(true) : undefined}
              />
            )}
            {result.data && (offset > 0 || result.data.next !== null) && (
              <nav className="paging" aria-label="检索分页">
                <Button disabled={!offset} onClick={() => changePage(Math.max(0, offset - PAGE))}>
                  上一页
                </Button>
                <span>第 {Math.floor(offset / PAGE) + 1} 页</span>
                <Button disabled={result.data.next === null} onClick={() => changePage(result.data.next!)}>
                  下一页
                </Button>
              </nav>
            )}
          </div>
        </div>
        {doc && (
          <div className="reader-slot" hidden={small && assistantVisible}>
            <Suspense fallback={<Loading title="正在打开文档" />}>
              <Reader
                key={doc}
                id={doc}
                context={ctx}
                query={v.q || ""}
                wide={wide}
                onWide={() => setWide(!wide)}
                assistTarget={assistTarget}
                setUnavailable={setUnavailable}
                onJump={(evidence, label) => {
                  setMark({ evidence, label, nonce: performance.now() })
                  setMobileAsk(false)
                }}
                anchor={mark?.evidence.document_id === doc ? mark : undefined}
                onClose={close}
                onOpen={(id) => open(id)}
                onClearAnchor={clearPosition}
              />
            </Suspense>
          </div>
        )}
        <aside className="assistant" hidden={!assistantVisible} aria-label="资料助手">
          {!small && (
            <header className="assistant-header">
              {doc ? (
                <div className="ask-tabs" role="group" aria-label="提问范围">
                  {scopeButtons}
                </div>
              ) : (
                <h2>
                  <ForumOutlined />
                  资料助手
                </h2>
              )}
              <IconButton size="small" aria-label="收起资料助手" onClick={() => setWide(true)}>
                <Close />
              </IconButton>
            </header>
          )}
          <div className="assist-view" hidden={!readingGroup}>
            <Overview
              key={JSON.stringify([manual, scope.map((r) => r.id)])}
              ctx={ctx}
              rows={scope}
              sites={sites}
              open={fromGroup}
              reading={!!doc}
              dates={v.topic === "deadlines" && !v.undated}
              selection={manual}
              remove={select}
              reset={resetSelection}
              clearPosition={clearPosition}
            />
          </div>
          <div className="assist-view" hidden={readingGroup} ref={attach} />
        </aside>
      </main>
    </div>
  )
}
