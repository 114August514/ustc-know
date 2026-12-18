import { useMemo } from "react"
import { ButtonBase } from "@mui/material"
import AccessTime from "@mui/icons-material/AccessTime"
import type { UseQueryResult } from "@tanstack/react-query"
import type { Context, Evidence } from "./api"
import { citationRange, type ReaderAnalysis, type ReaderDocument } from "./readerUtils"
import { Failure, Loading } from "./ui"
import QuestionPanel from "./GroupAsk"

type Props = {
  context: Context
  doc: ReaderDocument
  sha?: string | null
  analysis: UseQueryResult<ReaderAnalysis>
  current?: Evidence
  clearPosition: () => void
  jump: (evidence: Evidence, label: string) => void
}

export default function ReaderAssist({ context, doc, sha, analysis, current, jump, clearPosition }: Props) {
  const data = analysis.data
  const { excerpts, deadlines, valid } = useMemo(() => {
    const excerpts: Evidence[] = []
    const deadlines: Evidence[] = []
    if (sha && data) {
      for (const e of data.key_excerpts) if (citationRange(doc, sha, e)) excerpts.push(e)
      const events = data.knowledge.deadlines
      if (Array.isArray(events))
        for (const event of events) {
          if (event?.audience !== "institutional" && citationRange(doc, sha, event?.evidence)) {
            deadlines.push(event.evidence)
          }
        }
    }
    return {
      excerpts: excerpts.filter((e) => !deadlines.some((d) => d.start === e.start && d.end === e.end)),
      deadlines,
      valid: excerpts.length === data?.key_excerpts.length,
    }
  }, [data, doc, sha])
  if (sha === undefined || analysis.isPending) return <Loading title="正在加载速读" />
  if (analysis.isError) return <Failure error={analysis.error} retry={() => void analysis.refetch()} />
  if (!sha || !data || !valid) {
    return <p role="alert">无法核对本文出处，请重新打开文档。</p>
  }
  const title = doc.title
  return (
    <>
      <div className="scope-line">
        <span className="scope-title" title={title}>
          {title}
        </span>
      </div>
      <QuestionPanel
        clearPosition={clearPosition}
        ctx={context}
        scope={{ doc, sha }}
        suggestions={data.questions}
        open={(_id, e, label) => {
          if (e) jump(e, label || "原文依据")
        }}
      >
        <section className="reader-speed">
          {deadlines.map((e, i) => (
            <ButtonBase
              key={i}
              className="reader-pill"
              title="查看时间节点原文"
              onClick={() => jump(e, "时间节点")}
            >
              <AccessTime />
              <span>{e.quote}</span>
            </ButtonBase>
          ))}
          {excerpts.length > 0 && <h3>原文摘录</h3>}
          {excerpts.length ? (
            <ol className="reader-clauses">
              {excerpts.map((e) => (
                <li key={e.start}>
                  <ButtonBase
                    className="reader-clause"
                    aria-current={current?.start === e.start || undefined}
                    onClick={() => jump(e, "第 " + e.paragraph + " 段")}
                  >
                    <span className="reader-tag">第 {e.paragraph} 段</span>
                    <span>{e.quote}</span>
                  </ButtonBase>
                </li>
              ))}
            </ol>
          ) : (
            !deadlines.length && <span>暂未提取到要点，可直接阅读正文。</span>
          )}
        </section>
      </QuestionPanel>
    </>
  )
}
