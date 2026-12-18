import { Button, Checkbox } from "@mui/material"
import ForumOutlined from "@mui/icons-material/ForumOutlined"
import SwapVert from "@mui/icons-material/SwapVert"
import Schedule from "@mui/icons-material/Schedule"
import AttachFile from "@mui/icons-material/AttachFile"
import OpenInNew from "@mui/icons-material/OpenInNew"
import { viewLabel, canSelect, formatLabel, type Listing } from "./api"
import { deptName, remaining } from "./state"
import type { StreamProps } from "./Overview"
import { matchCampusSystems } from "./systems"

function Highlight({ text, q }: { text: string; q?: string }) {
  const terms = q
    ?.split(/[\s"]+/)
    .filter(Boolean)
    .sort((a, b) => b.length - a.length)
    .slice(0, 12)
  if (!terms?.length) return <>{text}</>
  const pattern = terms.map((t) => t.replace(/[.*+?^(){}$|[\]\\]/g, "\\$&")).join("|")
  const parts = text.split(new RegExp("(" + pattern + ")", "igu"))
  return <>{parts.map((s, i) => (i % 2 ? <mark key={i}>{s}</mark> : s))}</>
}

export function Results({
  ctx,
  rows,
  view,
  open,
  sites,
  total,
  sort,
  filter,
  clear,
  select,
  selected,
  resetSelection,
  small,
  showAssistant,
  assistantVisible,
}: StreamProps & {
  total: number
  sort: () => void
  filter: (s: string) => void
  clear: () => void
  select: (row: Listing) => void
  selected: Listing[]
  resetSelection: () => void
  small: boolean
  assistantVisible: boolean
  showAssistant?: () => void
}) {
  const sorted = view.sort ?? (view.q ? "relevance" : "newest")
  const orderedFeed = view.topic === "deadlines" || view.topic === "forms"
  const filtered = view.source || view.format || view.year || view.dept || view.attachments
  const shortcuts = view.q ? matchCampusSystems(view.q) : []
  return (
    <>
      {shortcuts.length > 0 && (
        <nav className="shortcuts" aria-label="常用系统直达">
          {shortcuts.map((l) => (
            <a href={l.url} key={l.url} target="_blank" rel="noreferrer">
              {l.name} <OpenInNew />
            </a>
          ))}
        </nav>
      )}
      <div className="result-tools">
        <span role="status">
          {total} 条结果
          {small && viewLabel(ctx) && <span className="meta"> · {viewLabel(ctx)}</span>}
        </span>
        {!small && selected.length > 0 && !assistantVisible && (
          <Button onClick={resetSelection}>清空选择 ({selected.length})</Button>
        )}
        {!orderedFeed && total > 0 && view.q && (
          <Button className="sort" endIcon={<SwapVert />} onClick={sort}>
            {sorted === "newest" ? "按最新" : "按相关度"}
          </Button>
        )}
        {showAssistant && (
          <Button className="open-assistant" startIcon={<ForumOutlined />} onClick={showAssistant}>
            {selected.length ? "问已选 " + selected.length + " 份" : "资料助手"}
          </Button>
        )}
      </div>
      {!rows.length && (
        <div className="blank" role="status">
          <h2>{total ? "这一页没有结果" : "没有找到匹配的资料"}</h2>
          <p>请尝试简短的关键词，或移除部分筛选条件。</p>
          <Button onClick={clear}>{filtered || total ? "重置筛选与分页" : "浏览全部动态"}</Button>
        </div>
      )}
      {selected.length >= 12 && (
        <div className="quiet" role="status">
          已达到 12 份上限，可移除部分资料后再选。
        </div>
      )}
      <ol className="results">
        {rows.map((row, i) => {
          const site = sites.find((s) => s.source_id === row.source)
          const name = row.name || site?.source_name || row.source
          const dept = deptName(row.department || site?.department_type)
          const checked = selected.some((s) => s.id === row.id)
          return (
            <li
              key={row.id + ":" + i}
              data-doc={row.id}
              className={checked ? "hit selected" : "hit"}
              onClick={(e) => {
                if (!(e.target as Element).closest("button,input,label,a") && !window.getSelection()?.toString())
                  open(row.id)
              }}
            >
              <div className="hit-copy">
                <div className="byline">
                  <button className="source text-btn" title={"只看" + name} onClick={() => filter(row.source)}>
                    <span aria-hidden="true">{Array.from(name)[0]}</span>
                    {name}
                  </button>
                  {dept && dept !== deptName(view.dept) && <span>› {dept}</span>}
                  <span>{formatLabel(row.format)}</span>
                  <time title="发布日期">{row.published || "日期未注明"}</time>
                  {row.restricted && <span>{row.loginRequired ? "需登录原站" : "仅基本信息"}</span>}
                </div>
                <div className="hit-line">
                  <h2>
                    <button
                      className="hit-title text-btn"
                      aria-current={view.doc === row.id ? "true" : undefined}
                      onClick={() => open(row.id)}
                    >
                      <Highlight text={row.title} q={view.q} />
                    </button>
                  </h2>
                  {row.newer && (
                    <button className="text-btn newer" onClick={() => open(row.newer!)}>
                      查看新版
                    </button>
                  )}
                </div>
                {!row.form && row.snippet && (
                  <p>
                    <Highlight text={row.snippet} q={view.q} />
                  </p>
                )}
                <div className="row-actions">
                  {row.deadline && (
                    <button
                      className={"when text-btn" + (row.deadline < ctx.asOf ? " expired" : "")}
                      onClick={() => open(row.id, row.evidence ?? undefined, "时间节点")}
                    >
                      <Schedule />
                      {remaining(row.deadline, ctx.asOf)}（{row.deadline}
                      {row.time ? " " + row.time : ""}）{row.hint}
                    </button>
                  )}
                  {!row.deadline && row.hint && <span className="quiet">{row.hint}</span>}
                  {row.formId && (
                    <button className="attachment text-btn" onClick={() => open(row.formId!)}>
                      <AttachFile /> 查看申请表
                    </button>
                  )}
                </div>
              </div>
              {canSelect(row) && (
                <label className="select-row" title={checked ? "移出所选资料" : "加入资料助手"}>
                  <Checkbox
                    checked={checked}
                    disabled={!checked && selected.length >= 12}
                    onChange={() => select(row)}
                    size="small"
                    inputProps={{ "aria-label": "选择" + row.title }}
                  />
                </label>
              )}
            </li>
          )
        })}
      </ol>
    </>
  )
}
