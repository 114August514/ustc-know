import { useState } from "react"
import { useQuery } from "@tanstack/react-query"
import { Button, IconButton } from "@mui/material"
import ExpandMore from "@mui/icons-material/ExpandMore"
import Close from "@mui/icons-material/Close"
import { summary, type Context, type Evidence, type Listing, type Source } from "./api"
import { type View } from "./state"
import { Failure, Loading } from "./ui"
import QuestionPanel from "./GroupAsk"

export type SelectDoc = (id: string, evidence?: Evidence, label?: string) => void
export type StreamProps = {
  ctx: Context
  rows: Listing[]
  view: View
  sites: Source[]
  open: SelectDoc
}

type Props = Omit<StreamProps, "view"> & {
  selection: boolean
  reading: boolean
  dates: boolean
  remove: (row: Listing) => void
  reset: () => void
  clearPosition: () => void
}

export function Overview({
  ctx,
  rows,
  sites,
  open,
  reading,
  dates,
  selection,
  remove,
  reset,
  clearPosition,
}: Props) {
  const [manage, setManage] = useState(false)
  const ids = rows.map((r) => r.id)
  const result = useQuery({
    queryKey: ["summary", ctx, ids],
    queryFn: ({ signal }) => summary(ctx, ids, signal),
    enabled: ids.length > 0,
  })
  if (!ids.length) return <p className="unreadable">当前没有可供提问的资料，请先查找有正文的通知或文件。</p>
  const points = (result.data || []).flatMap((item, i) => {
    const info = rows[i]
    const excerpt = info?.evidence || item.evidence[0]
    return excerpt ? [{ item, info, excerpt }] : []
  })
  const calendar = dates && points.length > 0 && points.every(({ info }) => info.deadline)
  return (
    <>
      <div className="scope-line">
        <Button
          aria-expanded={manage}
          aria-controls="scope-list"
          endIcon={<ExpandMore />}
          onClick={() => setManage(!manage)}
        >
          {reading && ids.length === 1 ? (
            <span className="picked-title" title={rows[0].title}>
              {rows[0].title}
            </span>
          ) : reading ? (
            "管理来源"
          ) : (
            (selection ? "已选 " : "本页 ") + ids.length + " 份资料"
          )}
        </Button>
        {selection && <Button onClick={reset}>清空已选</Button>}
      </div>
      <div id="scope-list" hidden={!manage} className="scope-list">
        {rows.map((row) => (
          <div key={row.id}>
            <button className="text-btn" onClick={() => open(row.id)}>
              {row.title}
            </button>
            {selection && (
              <IconButton size="small" aria-label={"移除" + row.title} onClick={() => remove(row)}>
                <Close />
              </IconButton>
            )}
          </div>
        ))}
      </div>
      <QuestionPanel ctx={ctx} scope={{ ids }} open={open} clearPosition={clearPosition}>
        {result.isPending ? (
          <Loading title="正在整理原文" />
        ) : result.isError ? (
          <Failure error={result.error} retry={() => void result.refetch()} />
        ) : (
          <section className="overview" aria-label={selection ? "所选资料摘录" : "本页资料摘录"}>
            <h3>{calendar ? "截止时间一览" : "原文摘录"}</h3>
            <ol className={calendar ? "date-index" : undefined}>
              {points.map(({ item, info, excerpt }, i) => {
                const name =
                  info.name || sites.find((s) => s.source_id === info.source)?.source_name || info.source
                const go = () => open(item.document_id, excerpt, "引用 [" + (i + 1) + "]")
                return (
                  <li key={item.document_id}>
                    <button className="cite" aria-label={"查看引用 [" + (i + 1) + "] " + item.title} onClick={go}>
                      {calendar ? (
                        <time dateTime={info.deadline!}>
                          {info.deadline!.slice(5).replace("-", "/")}
                          <small>{info.time}</small>
                        </time>
                      ) : (
                        i + 1
                      )}
                    </button>
                    <div>
                      <div className="cite-heading">
                        <button className="text-btn" onClick={go}>
                          {item.title}
                        </button>
                        <span className="meta">{name}</span>
                        {info.published && <time className="meta">{info.published}</time>}
                        {calendar && info.hint && <span className="meta">{info.hint}</span>}
                      </div>
                      {!calendar && <p>{excerpt.quote}</p>}
                      {info.formId && (
                        <button className="text-btn cite-action" onClick={() => open(info.formId!)}>
                          查看申请表
                        </button>
                      )}
                      {info.newer && (
                        <button className="text-btn cite-action" onClick={() => open(info.newer!)}>
                          查看新版
                        </button>
                      )}
                    </div>
                  </li>
                )
              })}
            </ol>
            {result.data
              .filter((item) => !item.evidence.length)
              .map((d) => (
                <p className="quiet" key={d.document_id}>
                  《{d.title}》没有可摘录的正文。
                </p>
              ))}
          </section>
        )}
      </QuestionPanel>
    </>
  )
}
