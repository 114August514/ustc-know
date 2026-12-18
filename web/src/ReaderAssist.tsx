import { useEffect, useMemo, useRef, useState } from "react";
import { Button, ButtonBase, LinearProgress } from "@mui/material";
import AccessTime from "@mui/icons-material/AccessTime";
import AutoAwesome from "@mui/icons-material/AutoAwesome";
import { useMutation, type UseQueryResult } from "@tanstack/react-query";
import { askDocument, errorText, type Context, type Evidence } from "./api";
import { citationRange, type ReaderAnalysis, type ReaderDocument } from "./readerUtils";

type Jump = (evidence: Evidence, label: string) => void;
type AssistProps = {
  context: Context;
  doc: ReaderDocument;
  sha?: string | null;
  analysis: UseQueryResult<ReaderAnalysis>;
  current?: Evidence;
  jump: Jump;
  clear: () => void;
};

type Reply = Awaited<ReturnType<typeof askDocument>>;
type Action = "local" | "model" | "summary";
const summaryQuestion = "请概括本文的核心要点、适用对象、办理方式和时间节点，逐条标注原文依据。未提及的事项不作推测。";

function verifiedReply(doc: ReaderDocument, sha: string, reply: Reply) {
  if (reply.document_id !== doc.document_id || reply.backend !== doc.backend || reply.snapshot_id !== doc.snapshot_id ||
      !Array.isArray(reply.evidence) || !reply.evidence.every(e => citationRange(doc, sha, e))) return false;
  if (reply.status === "insufficient_evidence") return true;
  if (reply.status !== "evidence_found" || !reply.evidence.length) return false;
  if (reply.mode !== "model") return reply.mode === "extractive" || reply.mode === "extractive_fallback";
  return Array.isArray(reply.claims) && reply.claims.length > 0 && reply.claims.every(claim =>
    typeof claim?.text === "string" && claim.text.trim() && Array.isArray(claim.refs) &&
    claim.refs.length > 0 && claim.refs.every(ref => Number.isInteger(ref) && ref >= 1 && ref <= reply.evidence.length));
}

function Answer({ reply, action, jump }: { reply: Reply; action: Action; jump: Jump }) {
  const fallback = reply.mode === "extractive_fallback" || Boolean(reply.fallback_reason);
  return (
    <div className="reader-reply" role="status">
      {fallback && <span className="reader-small">模型暂不可用，已改用本地原文检索</span>}
      {reply.status === "insufficient_evidence" ? "本文未找到足够的原文依据。请换个问题再试。" :
        reply.mode === "model" && !fallback ? <>
          <span className="reader-small">{action === "summary" ? "AI 速读" : "AI 回答"} · {reply.model}　点击编号核对原文</span>
          {reply.claims.map((claim, i) => (
            <p key={i} className="reader-claim">
              {claim.text}
              {Array.from(new Set(claim.refs)).map(ref => {
                const source = reply.evidence[ref - 1];
                return <ButtonBase className="reader-cite" key={ref} title={source.quote}
                  aria-label={"查看出处 [" + ref + "]，第 " + source.paragraph + " 段"}
                  onClick={() => jump(source, "出处 [" + ref + "]")}>[{ref}]</ButtonBase>;
              })}
            </p>
          ))}
        </> : <>
          <span className="reader-small">原文摘录</span>
          {reply.evidence.map((e, i) => (
            <ButtonBase key={e.start} className="reader-answer" onClick={() => jump(e, "出处 [" + (i + 1) + "]")}>
              [{i + 1}] 第 {e.paragraph} 段　{e.quote}
            </ButtonBase>
          ))}
        </>}
    </div>
  );
}

function QuestionBox({ context, doc, sha, suggestions, jump, clear }: {
  context: Context; doc: ReaderDocument; sha: string; suggestions: string[]; jump: Jump; clear: () => void;
}) {
  const [input, setInput] = useState("");
  const request = useRef<AbortController | null>(null);
  const output = useRef<HTMLDivElement>(null);
  const withModel = context.demo && Boolean(context.model?.trim());
  useEffect(() => () => request.current?.abort(), []);

  // Only an explicit AI action may send a question. Never queue it for later
  // on reconnect, and keep each response scoped to this opened reader.
  const answer = useMutation({
    retry: false,
    gcTime: 0,
    networkMode: "always",
    mutationFn: async ({ question, action, signal }: { question: string; action: Action; signal: AbortSignal }) => {
      signal.throwIfAborted();
      const result = await askDocument(context, doc.document_id, question, signal, action !== "local");
      signal.throwIfAborted();
      return verifiedReply(doc, sha, result) ? result : null;
    },
    onSettled: () => { request.current = null; },
  });
  useEffect(() => {
    if (answer.isSuccess || answer.isError) output.current?.scrollIntoView({ block: "nearest" });
  }, [answer.isError, answer.isSuccess]);

  function submit(action: Action, value = input) {
    if (action !== "local" && !withModel) return;
    const question = action === "summary" ? summaryQuestion : value.trim();
    if (!question || request.current || answer.isPending || Array.from(question).length > 300) return;
    const controller = new AbortController();
    request.current = controller;
    if (action !== "summary") setInput(question);
    clear();
    answer.mutate({ question, action, signal: controller.signal });
  }

  const waiting = answer.isPending;
  const disabled = waiting || !input.trim();
  return (
    <div className="reader-ask">
      <div className="reader-ask-heading">
        <label htmlFor="reader-question">文档内提问</label>
        {withModel && <Button aria-describedby="reader-privacy" disabled={waiting}
          onClick={() => submit("summary")}>AI 速读</Button>}
      </div>
      {withModel && <p id="reader-privacy" className="reader-small">
        点击 AI 操作即确认仅含虚构演示内容。本篇资料和问题将发送至 DeepSeek-Flash，请勿输入个人信息。
      </p>}
      {suggestions.length > 0 && (
        <div className="reader-questions" role="group" aria-label="推荐追问问题">
          {withModel && <span className="reader-small">点击建议直接用 AI 提问</span>}
          {suggestions.map(q => <Button key={q} variant="outlined" disabled={waiting}
            aria-describedby={withModel ? "reader-privacy" : undefined}
            aria-label={withModel ? "AI 提问 " + q : q}
            onClick={() => submit(withModel ? "model" : "local", q)}>{q}</Button>)}
        </div>
      )}
      <form className={withModel ? "reader-dual" : undefined}
        onSubmit={event => { event.preventDefault(); submit("local"); }}>
        <input id="reader-question" aria-label="针对当前文档提问" type="text" maxLength={300} autoComplete="off"
          placeholder={withModel ? "输入演示问题，回车本地查询" : "输入问题，定位本文段落…"}
          aria-describedby={withModel ? "reader-privacy" : undefined} value={input} readOnly={waiting}
          onChange={event => { setInput(event.target.value); answer.reset(); }} />
        <div className="reader-ask-actions">
          <Button type="submit" className={withModel ? undefined : "reader-tonal"} disabled={disabled}>
            {withModel ? "本地追问" : "提问"}
          </Button>
          {withModel && <Button type="button" className="reader-tonal" aria-describedby="reader-privacy"
            disabled={disabled} onClick={() => submit("model")}>AI 提问</Button>}
        </div>
      </form>
      {waiting && <LinearProgress aria-label={answer.variables.action === "local" ? "正在检索本文出处" : "正在等待 AI 回答"} />}
      {(answer.isSuccess || answer.isError) && <div ref={output}>
        {answer.isError ? <div className="reader-note reader-error" role="alert">
          {answer.variables.action === "local" ? <>
            {errorText(answer.error)}
            <button className="reader-link" onClick={() => submit("local")}>重试</button>
          </> : "未收到回答。请求可能已发送，可改用本地追问。"}
        </div> : answer.data === null ?
          <div className="reader-note reader-error" role="alert">无法核对回答与本文出处，已隐藏结果。请重新打开文档。</div> :
          <Answer reply={answer.data} action={answer.variables.action} jump={jump} />}
      </div>}
    </div>
  );
}

export default function ReaderAssist({ context, doc, sha, analysis, current, jump, clear }: AssistProps) {
  const data = analysis.data;
  const { excerpts, deadlines } = useMemo(() => {
    const excerpts: Evidence[] = [];
    const deadlines: Evidence[] = [];
    if (sha && data) {
      for (const e of data.key_excerpts) if (citationRange(doc, sha, e)) excerpts.push(e);
      const events = data.knowledge.deadlines;
      if (Array.isArray(events)) for (const event of events) {
        if (event?.audience !== "institutional" && citationRange(doc, sha, event?.evidence)) {
          deadlines.push(event.evidence);
        }
      }
    }
    return { excerpts, deadlines };
  }, [data, doc, sha]);

  const loading = analysis.isPending || sha === undefined;
  const invalid = !sha || excerpts.length !== data?.key_excerpts.length;
  const status = loading ? "正在解析…" : analysis.isError || invalid ? "暂不可用" : excerpts.length + " 条要点";
  return (
    <details className="reader-speed">
      <summary>
        <span><AutoAwesome />本文速读</span>
        <span className="reader-small">{status}</span>
      </summary>
      <div className="reader-speed-body">
        {loading ? <LinearProgress aria-label="正在加载速读" /> :
          analysis.isError ? (
            <div className="reader-note reader-error" role="alert">
              {errorText(analysis.error)}
              <button className="reader-link" onClick={() => void analysis.refetch()}>重试</button>
            </div>
          ) : !sha || invalid ? (
            <div className="reader-note reader-error" role="alert">无法核对本文出处，请重新打开文档。</div>
          ) : (
            <>
              {deadlines.length > 0 && <div className="reader-pills">
                {deadlines.map((e, i) => (
                  <ButtonBase className="reader-pill" key={i} title="查看时间节点原文"
                    onClick={() => jump(e, "时间节点")}>
                    <AccessTime /><span>{e.quote}</span>
                  </ButtonBase>
                ))}
              </div>}
              {excerpts.length > 0 ? (
                <ol className="reader-clauses">
                  {excerpts.map(e => <li key={e.start}>
                    <ButtonBase className="reader-clause" aria-current={current?.start === e.start || undefined}
                      onClick={() => jump(e, "第 " + e.paragraph + " 段")}>
                      <span className="reader-tag">第 {e.paragraph} 段</span>
                      <span className="reader-quote">{e.quote}</span>
                    </ButtonBase>
                  </li>)}
                </ol>
              ) : <span>暂未提取到要点，可直接阅读正文。</span>}
              <QuestionBox context={context} doc={doc} sha={sha} suggestions={analysis.data.questions}
                jump={jump} clear={clear} />
            </>
          )}
      </div>
    </details>
  );
}
