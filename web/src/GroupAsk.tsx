import { useEffect, useRef, useState, type ReactNode } from "react"
import { useMutation } from "@tanstack/react-query"
import { Button, ButtonBase, Tooltip } from "@mui/material"
import AutoAwesomeOutlined from "@mui/icons-material/AutoAwesomeOutlined"
import ArrowUpward from "@mui/icons-material/ArrowUpward"
import Search from "@mui/icons-material/Search"
import { errorText, type Context } from "./api"
import { answerWithSources, type Scope } from "./answers"
import { Loading } from "./ui"
import type { SelectDoc } from "./Overview"

const documentSummary =
  "请概括本文的核心要点、适用对象、办理方式和时间节点，逐条标注原文依据。未提及的事项不作推测。"
const groupSummary = "请按材料分别汇总核心事项、时间和办理要求，标注标题和出处。不要把不同事项的条件混用。"
type Action = "local" | "model" | "summary"
type Verified = NonNullable<Awaited<ReturnType<typeof answerWithSources>>>

function Answer({
  response,
  open,
  single,
  summary,
}: {
  response: Verified
  open: SelectDoc
  single: boolean
  summary: boolean
}) {
  const { reply, titles } = response
  const fallback = reply.mode === "extractive_fallback" || !!reply.fallback_reason
  return (
    <div className={single ? "reader-reply" : "group-response"} role="status">
      <span className="answer-label">
        {fallback
          ? "模型暂不可用，已改用本地原文检索"
          : reply.mode === "model"
            ? (summary ? "AI 总结" : "AI 回答") + " · " + reply.model
            : "原文摘录"}
      </span>
      {reply.status === "insufficient_evidence" ? (
        <p>{single ? "本文未找到足够的原文依据。" : "所选材料中没有足够的原文依据。"}请试试其他问题。</p>
      ) : reply.mode === "model" ? (
        reply.claims.map((claim, i) => (
          <p key={i} className="reader-claim">
            {claim.text}{" "}
            {Array.from(new Set(claim.refs)).map((n) => {
              const e = reply.evidence[n - 1]
              const desc = titles.get(e.document_id) + " · 第 " + e.paragraph + " 段"
              return (
                <Tooltip
                  key={n}
                  enterDelay={200}
                  title={
                    <>
                      <strong>{desc}</strong>
                      <br />
                      {e.quote}
                    </>
                  }
                >
                  <ButtonBase
                    className="reader-cite"
                    aria-label={"查看出处 [" + n + "] " + desc}
                    onClick={() => open(e.document_id, e, "出处 [" + n + "]")}
                  >
                    {n}
                  </ButtonBase>
                </Tooltip>
              )
            })}
          </p>
        ))
      ) : (
        reply.evidence.map((e, i) => (
          <ButtonBase
            key={i}
            className="reader-answer"
            onClick={() => open(e.document_id, e, "出处 [" + (i + 1) + "]")}
          >
            <strong>
              {single ? "" : titles.get(e.document_id) + " · "}第 {e.paragraph} 段
            </strong>
            <span>{e.quote}</span>
          </ButtonBase>
        ))
      )}
    </div>
  )
}

// Both reading and selection use the same explicit send boundary. The parent
// keys this panel to the document or exact ordered selection, never to a page.
export default function QuestionPanel({
  ctx,
  scope,
  open,
  clearPosition,
  suggestions = [],
  children,
}: {
  ctx: Context
  scope: Scope
  open: SelectDoc
  clearPosition: () => void
  suggestions?: string[]
  children: ReactNode
}) {
  const single = "doc" in scope
  const withModel = ctx.demo && !!ctx.model
  const [input, setInput] = useState("")
  const [showAnswer, setShowAnswer] = useState(false)
  const request = useRef<AbortController | null>(null)
  const field = useRef<HTMLInputElement>(null)
  const panel = useRef<HTMLDivElement>(null)
  const inputID = single ? "reader-question" : "group-question"
  const privacy = inputID + "-privacy"
  useEffect(() => () => request.current?.abort(), [])
  const answer = useMutation({
    retry: false,
    gcTime: 0,
    networkMode: "always",
    mutationFn: ({ question, action, signal }: { question: string; action: Action; signal: AbortSignal }) =>
      answerWithSources(ctx, scope, question, action !== "local", signal),
    onSuccess: (data, { action }) => {
      if (data && action !== "summary") setInput("")
    },
    onSettled: () => {
      request.current = null
    },
  })
  const waiting = answer.isPending
  const submit = (action: Action) => {
    if ((action !== "local" && !withModel) || request.current || waiting) return
    const q = action === "summary" ? (single ? documentSummary : groupSummary) : input.trim()
    if (!q || Array.from(q).length > 300) return
    // Reference numbers are local to one reply. Retire the previous
    // highlight before a new reply can reuse the same number.
    clearPosition()
    request.current = new AbortController()
    setShowAnswer(true)
    answer.mutate({ question: q, action, signal: request.current.signal })
  }
  useEffect(() => {
    if (panel.current) panel.current.scrollTop = 0
  }, [showAnswer, answer.submittedAt])

  return (
    <div className={single ? "question-panel reader-ask" : "question-panel group-ask"}>
      {answer.variables && (
        <div className="answer-switch">
          <Button onClick={() => setShowAnswer(!showAnswer)}>
            {showAnswer ? "查看原文摘录" : waiting ? "正在回答…" : "返回回答"}
          </Button>
        </div>
      )}
      <div ref={panel} className="assistant-scroll" tabIndex={0} aria-label="资料与回答">
        {showAnswer && answer.variables ? (
          <>
            <div className="asked">
              {answer.variables.action === "summary"
                ? single
                  ? "总结这篇文档"
                  : "汇总这些资料"
                : answer.variables.question}
            </div>
            {waiting && (
              <Loading title={answer.variables.action === "local" ? "正在查找原文" : "正在等待 AI 回答"} />
            )}
            {answer.isError && (
              <p role="alert">
                {errorText(answer.error)}
                {answer.variables.action !== "local" && " 请求可能已发送，可改用本地查找。"}
                {answer.variables.action === "local" && <Button onClick={() => submit("local")}>重试</Button>}
              </p>
            )}
            {answer.isSuccess &&
              (answer.data ? (
                <Answer
                  response={answer.data}
                  open={open}
                  single={single}
                  summary={answer.variables.action === "summary"}
                />
              ) : (
                <p role="alert">无法核对回答与原文出处，已隐藏结果。</p>
              ))}
          </>
        ) : (
          children
        )}
      </div>
      <div className="composer">
        <div className="suggestions">
          {withModel && (
            <Button
              aria-describedby={privacy}
              className="brief"
              disabled={waiting}
              onClick={() => submit("summary")}
              startIcon={<AutoAwesomeOutlined />}
            >
              {single ? "AI 速读" : "AI 汇总"}
            </Button>
          )}
          {suggestions.slice(0, 2).map((q) => (
            <Button
              key={q}
              disabled={waiting}
              onClick={() => {
                setInput(q)
                field.current?.focus()
              }}
            >
              {q}
            </Button>
          ))}
        </div>
        <form
          onSubmit={(e) => {
            e.preventDefault()
            submit("local")
          }}
        >
          <input
            ref={field}
            id={inputID}
            className={single ? undefined : "group-input"}
            type="text"
            autoComplete="off"
            aria-label={single ? "针对当前文档提问" : "基于所选资料提问"}
            aria-describedby={withModel ? privacy : undefined}
            placeholder={single ? "问这篇文档…" : scope.ids.length === 1 ? "问所选的 1 份资料…" : "询问这些资料…"}
            maxLength={300}
            readOnly={waiting}
            value={input}
            onChange={(e) => setInput(e.target.value)}
          />
          <div className="ask-actions">
            <Button
              type="submit"
              title="回车只在本地查找原文"
              startIcon={<Search />}
              disabled={!input.trim() || waiting}
            >
              查找原文
            </Button>
            {withModel && (
              <Button
                type="button"
                variant="contained"
                endIcon={<ArrowUpward />}
                aria-describedby={privacy}
                disabled={!input.trim() || waiting}
                onClick={() => submit("model")}
              >
                AI 提问
              </Button>
            )}
          </div>
        </form>
        {withModel && (
          <p className="quiet" id={privacy}>
            仅限虚构演示。AI 将问题与{single ? "本文" : scope.ids.length === 1 ? "所选文档" : "所选资料的相关原文"}
            发往 {ctx.model}。
          </p>
        )}
      </div>
    </div>
  )
}
