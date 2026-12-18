import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { Button, LinearProgress, Tab, Tabs } from "@mui/material";
import Close from "@mui/icons-material/Close";
import OpenInFull from "@mui/icons-material/OpenInFull";
import CloseFullscreen from "@mui/icons-material/CloseFullscreen";
import FileDownloadOutlined from "@mui/icons-material/FileDownloadOutlined";
import OpenInNew from "@mui/icons-material/OpenInNew";
import { analyzeDocument, errorText, formatLabel, type Anchor, type Context, type Evidence } from "./api";
import ReaderAssist from "./ReaderAssist";
import { CitedText, renderReading } from "./ReaderBody";
import ReaderRelations, { LinkedNotice, readerQuery } from "./ReaderRelations";
import {
  bodySha256, canReadText, citationRange, documentIds, readerLinks, textNotice,
  type ReaderAnalysis, type ReaderDocument,
} from "./readerUtils";

const PdfReader = lazy(() => import("./PdfReader"));
type View = "pdf" | "text" | "relations";
interface Props {
  context: Context;
  id: string;
  query: string;
  anchor?: Anchor;
  wide: boolean;
  onWide: () => void;
  onClose: () => void;
  onOpen: (id: string) => void;
  onClearAnchor: () => void;
}

function center(node?: HTMLElement | null) {
  node?.scrollIntoView({
    block: "center",
    behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth",
  });
}

function useFingerprint(doc: ReaderDocument) {
  const [result, setResult] = useState<{ body: string; hash: string | null }>();
  useEffect(() => {
    if (!canReadText(doc)) return;
    let active = true;
    const { body } = doc;
    void bodySha256(body).then(
      hash => { if (active) setResult({ body, hash }); },
      () => { if (active) setResult({ body, hash: null }); },
    );
    return () => { active = false; };
  }, [doc]);
  return result?.body === doc.body ? result.hash : undefined;
}

function CloseReader({ onClose }: Pick<Props, "onClose">) {
  return <Button onClick={onClose} startIcon={<Close />}>
    <span className="reader-desktop">关闭</span><span className="reader-mobile">返回列表</span>
  </Button>;
}

function DocumentSheet(props: Props & { doc: ReaderDocument; analysis: UseQueryResult<ReaderAnalysis> }) {
  const { context, id, query, doc, anchor, wide, analysis, onOpen, onWide, onClose, onClearAnchor } = props;
  const links = readerLinks(context, doc);
  const readable = canReadText(doc);
  const notice = textNotice(doc, context.demo);
  const knowledge = analysis.data?.knowledge;
  const parent = documentIds([knowledge?.parent_id], id)[0];
  const newer = documentIds(knowledge?.newer_versions, id).filter(key => key !== parent);
  const files = documentIds(knowledge?.attachments, id);
  const related = new Set([...files, ...newer, ...(parent ? [parent] : [])]).size;
  const tabs: { id: View; label: string }[] = [];
  if (links.pdf) tabs.push({ id: "pdf", label: "演示 PDF" });
  tabs.push({ id: "text", label: links.pdf ? "提取文本" : "正文" });
  if (related || analysis.isError) {
    tabs.push({ id: "relations", label: related ? "附件与相关 (" + related + ")" : "附件与相关" });
  }

  const [view, setView] = useState<View>(links.pdf && !anchor ? "pdf" : "text");
  const tab = tabs.some(t => t.id === view) ? view : "text";
  const [raw, setRaw] = useState(false);
  const [local, setLocal] = useState<Anchor>();
  const [hit, setHit] = useState(0);
  const heading = useRef<HTMLHeadingElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const sha = useFingerprint(doc);
  const target = anchor ?? local;
  const range = useMemo(() => target && sha ? citationRange(doc, sha, target.evidence) : null, [target, sha, doc]);
  const reading = useMemo(() =>
    readable && tab === "text" && !target ? renderReading(doc, raw, query, hit) : { content: null, count: 0 },
  [doc, query, hit, readable, tab, raw, target]);

  useLayoutEffect(() => { heading.current?.focus({ preventScroll: true }); }, [id]);
  useLayoutEffect(() => {
    if (anchor) {
      setLocal(undefined);
      setView("text");
    }
  }, [anchor?.nonce]);
  useLayoutEffect(() => {
    setHit(0);
    if (panel.current) panel.current.scrollTop = 0;
  }, [query, tab, raw]);
  useLayoutEffect(() => {
    if (tab !== "text" || !range) return;
    const node = panel.current?.querySelector<HTMLElement>("[data-active-highlight]");
    node?.focus({ preventScroll: true });
    center(node);
  }, [tab, range]);

  const step = useCallback((delta: number) => {
    if (!reading.count) return;
    const index = (hit + delta + reading.count) % reading.count;
    setHit(index);
    center(panel.current?.querySelector<HTMLElement>('[data-reader-hit="' + index + '"]'));
  }, [hit, reading.count]);

  useEffect(() => {
    if (!reading.count) return;
    function onKey(event: KeyboardEvent) {
      if (event.defaultPrevented || event.isComposing || event.altKey || event.ctrlKey || event.metaKey ||
          event.key.toLowerCase() !== "n") return;
      if (event.target instanceof HTMLElement && (event.target.isContentEditable ||
          event.target.closest("input, textarea, select, [role='textbox']"))) return;
      if (document.querySelector("[role='dialog'], [role='menu'], [role='listbox'], dialog[open]")) return;
      event.preventDefault();
      step(event.shiftKey ? -1 : 1);
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [reading.count, step]);

  function clear() {
    setLocal(undefined);
    setRaw(false);
    if (anchor) onClearAnchor();
  }
  function jump(evidence: Evidence, label: string) {
    if (anchor) onClearAnchor();
    setLocal({ evidence, label, nonce: Date.now() });
    setView("text");
  }
  const via = { context, id, onOpen };
  const link = links.pdf ?? links.csv;
  return (
    <>
      <header className="reader-header">
        <div className="reader-title">
          <h2 ref={heading} tabIndex={-1}>{doc.title}</h2>
          <div className="reader-controls">
            <Button className="reader-desktop" onClick={onWide} startIcon={wide ? <CloseFullscreen /> : <OpenInFull />}>
              {wide ? "分栏" : "全宽"}
            </Button>
            <CloseReader onClose={onClose} />
          </div>
        </div>
        <div className="reader-meta">
          <span>{doc.source_name}</span><span>{formatLabel(doc.format)}</span>
          <span>{doc.published_date ? "发布于 " + doc.published_date : "日期未注明"}</span>
          {context.demo && <span>虚构材料</span>}
        </div>
        <div className="reader-nav">
          <Tabs value={tab} onChange={(_, next: View) => setView(next)} aria-label="阅读器视图切换">
            {tabs.map(t => <Tab id={"reader-tab-" + t.id} key={t.id} label={t.label} value={t.id}
              aria-controls="reader-panel" />)}
          </Tabs>
          {(link || links.official) && <div className="reader-links">
            {link && <Button className="reader-tonal" href={link} download startIcon={<FileDownloadOutlined />}>
              {links.pdf ? "下载演示 PDF" : "下载空白表（CSV）"}
            </Button>}
            {links.official && <Button variant="outlined" href={links.official} target="_blank" rel="noreferrer"
              startIcon={<OpenInNew />}>查看官网</Button>}
          </div>}
        </div>
      </header>

      <div id="reader-panel" role="tabpanel" aria-labelledby={"reader-tab-" + tab} ref={panel}
        className={tab === "pdf" ? "reader-scroll reader-pdf" : "reader-scroll"} tabIndex={0}>
        {newer.length > 0 && tab !== "relations" && <LinkedNotice {...via} id={newer[0]} kind="banner" />}
        {readable && tab !== "relations" &&
          <ReaderAssist context={context} doc={doc} sha={sha} analysis={analysis} current={target?.evidence}
            jump={jump} clear={clear} />}
        {tab === "relations" ? <ReaderRelations {...via} parent={parent} newer={newer} /> :
          tab === "pdf" && links.pdf ? (
            <Suspense fallback={<LinearProgress aria-label="正在加载 PDF 阅读器" />}>
              <PdfReader url={links.pdf} onText={() => setView("text")} />
            </Suspense>
          ) : (
            <>
              {notice && <div className="reader-note" role="status">
                <span>{notice}</span>
                {parent && <button className="reader-link" onClick={() => onOpen(parent)}>查看所属通知</button>}
              </div>}
              {target && (
                <div className={"reader-note " + (range ? "reader-primary" : "")} role="status">
                  {range ? <span>已定位原文段落　<strong>{target.label}</strong></span> :
                    readable && sha === undefined ? "正在核对原文…" : "无法核对这条引文，未定位正文。"}
                  <div className="reader-tools">
                    {links.pdf && <button className="reader-link" onClick={() => setView("pdf")}>回原件</button>}
                    <button className="reader-link" onClick={clear}>清除定位</button>
                  </div>
                </div>
              )}
              {target && readable
                ? range ? <CitedText body={doc.body} label={target.label} range={range} /> :
                  <article className="reader-raw">{doc.body}</article>
                : reading.content}
            </>
          )}
      </div>

      <footer className="reader-footer">
        <span>{doc.collected_at ? "收录于 " + doc.collected_at.slice(0, 10) : "收录日期未注明"}</span>
        {tab === "text" && readable && <div className="reader-tools">
          {reading.count > 0 && <div className="reader-tools" role="group" aria-label="命中位置">
            <span role="status">第 {hit + 1} / {reading.count} 处命中</span>
            <button className="reader-hit" title="上一处命中（Shift+N）" onClick={() => step(-1)}>上一处</button>
            <button className="reader-hit" title="下一处命中（N）" onClick={() => step(1)}>下一处</button>
          </div>}
          <button className="reader-link" onClick={() => target ? clear() : setRaw(!raw)}>
            {target || raw ? "切换排版视图" : "查看原始文本"}
          </button>
        </div>}
      </footer>
    </>
  );
}

export default function Reader(props: Props) {
  const { context, id, onClose } = props;
  const doc = useQuery(readerQuery(context, id));
  const analysis = useQuery({
    queryKey: ["analysis", context.backend, context.snapshot_id, id],
    queryFn: ({ signal }) => analyzeDocument(context, id, signal),
    staleTime: Infinity,
  });
  return (
    <aside className="reader-outer" aria-label="文档阅读器与速读辅助">
      <div className="reader-sheet">
        {doc.data ? <DocumentSheet {...props} doc={doc.data} analysis={analysis} /> : (
          <div className="reader-loading">
            {doc.isError ? <div role="alert" className="reader-note reader-error">
              <span>文档加载失败。{errorText(doc.error)}</span>
              <button className="reader-link" onClick={() => void doc.refetch()}>重试</button>
            </div> : <LinearProgress aria-label="正在打开文档" />}
            <CloseReader onClose={onClose} />
          </div>
        )}
      </div>
    </aside>
  );
}
