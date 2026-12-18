import { lazy, Suspense, StrictMode, useEffect, useState } from "react"
import { createRoot } from "react-dom/client"
import { createRootRoute, createRouter, RouterProvider } from "@tanstack/react-router"
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query"
import { Button, StyledEngineProvider, ThemeProvider, createTheme } from "@mui/material"
import { APP_NAME, health, sources } from "./api"
import { filtered, localHistory, parseView } from "./state"
import { Brand, Failure, HISTORY, Home, Loading, SystemsDialog, type Go } from "./ui"
import "./theme.css"

const Workspace = lazy(() => import("./Workspace"))
const root = createRootRoute({ validateSearch: parseView, component: App })
const router = createRouter({ routeTree: root })
declare module "@tanstack/react-router" {
  interface Register {
    router: typeof router
  }
}
const queries = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      refetchOnWindowFocus: false,
      staleTime: 60_000,
    },
  },
})
const style = getComputedStyle(document.documentElement)
const theme = createTheme({
  palette: { primary: { main: style.getPropertyValue("--md-sys-color-primary").trim() } },
  typography: { fontFamily: "var(--ustc-font-sans)", button: { textTransform: "none", letterSpacing: 0 } },
  components: {
    MuiButton: { defaultProps: { disableElevation: true } },
    MuiTab: { styleOverrides: { root: { textTransform: "none", letterSpacing: 0 } } },
  },
})

function App() {
  const view = root.useSearch()
  const navigate = root.useNavigate()
  const [tab, setTab] = useState<number | null>(null)
  const [expanded, setExpanded] = useState(false)
  const status = useQuery({ queryKey: ["health"], queryFn: ({ signal }) => health(signal) })
  const context = status.data
  const sites = useQuery({
    queryKey: ["sources", context],
    enabled: !!context,
    queryFn: ({ signal }) => sources(context!, signal),
  })
  const home = !view.q && !view.topic && !view.doc && !view.source && !view.dept
  useEffect(() => {
    if (home) setExpanded(false)
  }, [home])
  const go: Go = (next, replace = false) => {
    const bound =
      context && Object.values(next).some(Boolean)
        ? { ...next, snapshot: context.snapshot_id, backend: context.backend }
        : next
    void navigate({ to: "/", search: parseView(bound), replace, resetScroll: false })
  }
  function search(q: string) {
    if (q && !context?.privateView) {
      try {
        localStorage.setItem(
          HISTORY,
          JSON.stringify([q, ...localHistory(HISTORY).filter((s) => s !== q)].slice(0, 6)),
        )
      } catch {
        /* optional */
      }
    }
    go(filtered(view, { q: q || undefined, topic: q ? undefined : "all", sort: undefined, undated: undefined }))
  }
  useEffect(() => {
    document.title = view.q ? view.q + " - " + APP_NAME : APP_NAME
  }, [view.q])
  useEffect(() => {
    function key(e: KeyboardEvent) {
      if (
        e.key !== "/" ||
        e.ctrlKey ||
        e.metaKey ||
        e.altKey ||
        tab !== null ||
        expanded ||
        document.querySelector('[role="menu"]') ||
        e.isComposing ||
        (e.target as HTMLElement)?.closest("input,select,textarea,[contenteditable]")
      )
        return
      const box = document.querySelector<HTMLInputElement>("#query")
      if (box?.getClientRects().length) {
        e.preventDefault()
        box.focus()
        box.select()
      }
    }
    window.addEventListener("keydown", key)
    return () => window.removeEventListener("keydown", key)
  }, [tab, expanded])

  if (status.isError)
    return (
      <main className="entry-state">
        <Brand go={go} />
        <Failure error={status.error} retry={() => void status.refetch()} />
      </main>
    )
  if (!context) return <Loading title="正在连接文档服务" />
  if (
    (view.snapshot && context.snapshot_id !== view.snapshot) ||
    (view.backend && context.backend !== view.backend)
  )
    return (
      <main className="entry-state">
        <h1>资料版本已更新</h1>
        <p>原链接属于其他资料版本，请重新检索后打开。</p>
        <Button onClick={() => go({}, true)}>回到首页</Button>
      </main>
    )
  const allSources = sites.data || []
  const systems = () => setTab(0)
  // Backend and snapshot have already been checked against context above.
  // Binding them to a short link must not reset selection or focus on open.
  const { doc, offset, backend, snapshot, ...scope } = view
  return (
    <>
      {home ? (
        <Home ctx={context} sites={allSources} go={go} search={search} open={systems}>
          {sites.isError ? (
            <Failure error={sites.error} retry={() => void sites.refetch()} />
          ) : (
            <button className="text-btn footer-trigger" title="查看索引与引擎状态" onClick={() => setTab(2)}>
              {sites.data ? "已收录 " + sites.data.length + " 个来源" : "读取来源中"}
              {sites.data && context.privateView && (
                <> · {sites.data.reduce((n, s) => n + s.document_count, 0).toLocaleString("zh-CN")} 条记录
                  {" · "}{context.privateView.readable.toLocaleString("zh-CN")} 份有正文</>
              )}
            </button>
          )}
        </Home>
      ) : (
        <Suspense fallback={<Loading />}>
          <Workspace
            key={JSON.stringify([context, scope])}
            view={view}
            ctx={context}
            sites={allSources}
            go={go}
            search={search}
            systems={systems}
            showSites={() => setTab(1)}
            dialog={tab !== null}
            expanded={expanded}
            setExpanded={setExpanded}
          />
        </Suspense>
      )}
      <SystemsDialog
        context={context}
        sources={allSources}
        tab={tab}
        setTab={setTab}
        choose={(source) => {
          setTab(null)
          go(filtered(view, { source, dept: undefined, topic: home ? "all" : view.topic }))
        }}
      />
    </>
  )
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <StyledEngineProvider injectFirst>
      <ThemeProvider theme={theme}>
        <QueryClientProvider client={queries}>
          <RouterProvider router={router} />
        </QueryClientProvider>
      </ThemeProvider>
    </StyledEngineProvider>
  </StrictMode>,
)
