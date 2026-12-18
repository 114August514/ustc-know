import { useState, type ReactNode } from "react"
import { useQuery } from "@tanstack/react-query"
import DescriptionOutlined from "@mui/icons-material/DescriptionOutlined"
import GavelOutlined from "@mui/icons-material/GavelOutlined"
import ExploreOutlined from "@mui/icons-material/ExploreOutlined"
import ViewListOutlined from "@mui/icons-material/ViewListOutlined"
import ArrowForward from "@mui/icons-material/ArrowForward"
import { Button, IconButton, Dialog, DialogContent, DialogTitle, Tab, Tabs, LinearProgress } from "@mui/material"
import Apps from "@mui/icons-material/Apps"
import Close from "@mui/icons-material/Close"
import OpenInNew from "@mui/icons-material/OpenInNew"
import Search from "@mui/icons-material/Search"
import { viewLabel, list, APP_NAME, errorText, type Context, type Source } from "./api"
import { CAMPUS_SYSTEM_GROUPS } from "./systems"
import { deptName, localHistory, topics, type View } from "./state"

export type Go = (v: View, replace?: boolean) => void
export const HISTORY = "ustc-know.v2.history"

export function Brand({ home = false, go }: { home?: boolean; go: Go }) {
  return home ? (
    <div className="brand-hero">
      <img src="/ustc-emblem.png" width="56" height="56" alt="中国科学技术大学校徽" />
      <h1>{APP_NAME}</h1>
    </div>
  ) : (
    <button className="logo-home" onClick={() => go({})} aria-label="科大知道首页">
      <img src="/ustc-emblem.png" width="32" height="32" alt="" />
      <span>{APP_NAME}</span>
    </button>
  )
}

export function Loading({ title = "正在检索" }: { title?: string }) {
  return <LinearProgress aria-label={title} />
}

export function Failure({ error, retry }: { error: unknown; retry: () => void }) {
  return (
    <div className="failure" role="alert">
      <span>{errorText(error)}</span>
      <Button onClick={retry}>重试</Button>
    </div>
  )
}

export function SearchBox({
  hero = false,
  initial = "",
  search,
}: {
  hero?: boolean
  initial?: string
  search: (q: string) => void
}) {
  const [value, setValue] = useState(initial)
  return (
    <form
      className={hero ? "search-box hero-search" : "search-box bar-search"}
      role="search"
      aria-label="校内文档搜索"
      onSubmit={(e) => {
        e.preventDefault()
        search(value.trim())
      }}
    >
      {hero && <Search fontSize="small" />}
      <input
        id="query"
        type="search"
        placeholder="搜索通知、制度或申请表"
        autoComplete="off"
        maxLength={300}
        aria-label="搜索校内通知、制度与申请表"
        value={value}
        onChange={(e) => setValue(e.target.value)}
      />
      {value && (
        <IconButton
          size="small"
          aria-label="清空搜索词"
          onClick={() => {
            setValue("")
            document.getElementById("query")?.focus()
          }}
        >
          <Close />
        </IconButton>
      )}
      {hero ? (
        <Button variant="contained" type="submit" disableElevation>
          搜索
        </Button>
      ) : (
        <IconButton type="submit" aria-label="搜索" size="small">
          <Search />
        </IconButton>
      )}
    </form>
  )
}

export function SystemsButton({ open }: { open: () => void }) {
  return (
    <Button className="systems" aria-label="校内常用系统与收录官网" onClick={open}>
      <Apps fontSize="small" />
      <span>校内系统</span>
    </Button>
  )
}

const actions = [
  ["forms", DescriptionOutlined],
  ["policy", GavelOutlined],
  ["guide", ExploreOutlined],
  ["all", ViewListOutlined],
] as const

function Upcoming({ go, ctx, sites }: { go: Go; ctx: Context; sites: Source[] }) {
  const topic = "deadlines"
  const feed = useQuery({
    queryKey: ["list", ctx, { topic }],
    queryFn: ({ signal }) => list(ctx, { topic }, signal),
  })
  const upcoming = (feed.data?.items || [])
    .filter((r) => r.deadline && r.deadline >= ctx.asOf && !r.hint)
    .slice(0, 3)
  return (
    <section className="upcoming">
      <div className="upcoming-label">
        <h2>
          <button className="text-btn" onClick={() => go({ topic })}>
            近期截止
            <ArrowForward />
          </button>
        </h2>
        {viewLabel(ctx) && <span>{viewLabel(ctx)} · {ctx.asOf}</span>}
      </div>
      {feed.isPending ? (
        <Loading title="正在获取近期事项" />
      ) : feed.isError ? (
        <Failure error={feed.error} retry={() => void feed.refetch()} />
      ) : upcoming.length ? (
        <ul>
          {upcoming.map((r, i) => {
            const [, month, day] = r.deadline!.split("-")
            const date =
              (r.deadline!.slice(0, 4) === ctx.asOf.slice(0, 4) ? "" : r.deadline!.slice(0, 4) + " 年 ") +
              Number(month) +
              " 月 " +
              Number(day) +
              " 日"
            return (
              <li key={r.id + i}>
                <button onClick={() => go({ topic, doc: r.id })}>
                  <time dateTime={r.deadline!}>{date}</time>
                  <span>{r.title}</span>
                  <small>{r.name || sites.find((s) => s.source_id === r.source)?.source_name || ""}</small>
                </button>
              </li>
            )
          })}
        </ul>
      ) : (
        <p className="quiet">近期暂无明确的截止日期。</p>
      )}
    </section>
  )
}

export function Home({
  go,
  open,
  search,
  children,
  ctx,
  sites,
}: {
  go: Go
  open: () => void
  search: (s: string) => void
  children: ReactNode
  ctx: Context
  sites: Source[]
}) {
  const [recent, setRecent] = useState(() => ctx.privateView ? [] : localHistory(HISTORY))
  return (
    <div className="hero-shell">
      <div className="hero-top">
        <SystemsButton open={open} />
      </div>
      <main className="hero-main">
        <Brand go={go} home />
        <SearchBox hero search={search} />
        <nav className="quick" aria-label="高频专题">
          {actions.map(([key, Icon]) => (
            <Button key={key} startIcon={<Icon />} onClick={() => go({ topic: key })}>
              {topics.find(([id]) => id === key)?.[1]}
            </Button>
          ))}
        </nav>
        {recent.length > 0 && (
          <div className="recent">
            <span>最近搜索</span>
            {recent.slice(0, 3).map((q) => (
              <button key={q} title={q} className="text-btn" onClick={() => search(q)}>
                {q}
              </button>
            ))}
            <button
              className="clear-history text-btn"
              onClick={() => {
                setRecent([])
                try {
                  localStorage.removeItem(HISTORY)
                } catch {
                  /* private browsing */
                }
              }}
            >
              清空
            </button>
          </div>
        )}
        <Upcoming {...{ go, ctx, sites }} />
      </main>
      <footer className="hero-footer">{children}</footer>
    </div>
  )
}

export function SystemsDialog({
  tab,
  setTab,
  sources,
  context,
  choose,
}: {
  tab: number | null
  setTab: (n: number | null) => void
  sources: Source[]
  context: Context
  choose: (s: string) => void
}) {
  const [filter, setFilter] = useState("")
  const results = sources.filter((s) =>
    [s.source_name, s.source_id, deptName(s.department_type)]
      .join(" ")
      .toLowerCase()
      .includes(filter.toLowerCase().trim()),
  )
  return (
    <Dialog
      className="system-dialog"
      maxWidth="md"
      fullWidth
      open={tab !== null}
      onClose={() => setTab(null)}
      aria-labelledby="system-title"
    >
      <DialogTitle id="system-title">
        校内系统与收录官网
        <IconButton aria-label="关闭" onClick={() => setTab(null)}>
          <Close />
        </IconButton>
      </DialogTitle>
      <Tabs variant="fullWidth" value={tab ?? 0} onChange={(_, v: number) => setTab(v)} aria-label="校内系统">
        <Tab label="常用系统" />
        <Tab label={context.demo ? "演示来源 (" + sources.length + ")" : "收录官网 (" + sources.length + ")"} />
        {tab === 2 && <Tab label="引擎状态" />}
      </Tabs>
      <DialogContent>
        {tab === 0 &&
          CAMPUS_SYSTEM_GROUPS.map((g) => (
            <div key={g.id}>
              <h3>{g.label}</h3>
              <div className="system-list">
                {g.links.map((l) => (
                  <a key={l.url} href={l.url} target="_blank" rel="noreferrer">
                    <span>
                      <strong>{l.name}</strong>
                      <small>{l.detail}</small>
                    </span>
                    <OpenInNew fontSize="small" />
                  </a>
                ))}
              </div>
            </div>
          ))}
        {tab === 1 && (
          <>
            <input
              type="search"
              className="source-search"
              aria-label="查找站点"
              placeholder="按站名或部门查找"
              value={filter}
              onChange={(e) => setFilter(e.target.value)}
            />
            {context.demo && <p className="quiet">星桥大学为虚构校园，以下资料仅用于课程演示。</p>}
            <div className="system-list">
              {results.map((s) => (
                <button key={s.source_id} onClick={() => choose(s.source_id)}>
                  <span>
                    <strong>{s.source_name || s.source_id}</strong>
                    <small>
                      {s.document_count} 份文档，含 {s.attachment_count} 份附件
                    </small>
                  </span>
                  <Search fontSize="small" />
                </button>
              ))}
            </div>
            {!results.length && <p>未找到符合条件的来源。</p>}
          </>
        )}
        {tab === 2 && (
          <div className="engine">
            {context.privateView ? (
              <>
                <p>本机私有阅览，不调用外部模型。录屏前请核对个人信息。</p>
                <p>{context.privateView.readable.toLocaleString("zh-CN")} 份有正文，{context.privateView.login_required} 份需登录原站查看。其余条目仅展示基本信息。</p>
              </>
            ) : <p>{context.demo ? "课程演示使用虚构材料，请勿据此办事。" : "当前为已配置的只读资料。"}</p>}
            <p>检索引擎　{context.backend === "hbase" ? "HBase" : "SQLite"}</p>
            <p>
              来源　{sources.length} 个，共 {sources.reduce((n, s) => n + s.document_count, 0).toLocaleString("zh-CN")} 条记录
            </p>
            <p>查询日期　{context.asOf}</p>
            <p>
              快照　<code>{context.snapshot_id}</code>
            </p>
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
