import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ButtonBase, LinearProgress } from "@mui/material";
import {
  AnnotationMode,
  GlobalWorkerOptions,
  TextLayer,
  getDocument,
  type PDFDocumentLoadingTask,
  type PDFPageProxy,
  type RenderTask,
} from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import "pdfjs-dist/web/pdf_viewer.css";

GlobalWorkerOptions.workerSrc = workerUrl;
const GUIDE = "/transfer-guide.pdf";
const ZOOM = [75, 100, 125, 150, 200] as const;

type Failure = (failed: boolean) => void;

function Page({ page, fail }: { page: PDFPageProxy; fail: Failure }) {
  const sheet = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const host = sheet.current!;
    const base = page.getViewport({ scale: 1 });
    host.style.aspectRatio = `${base.width} / ${base.height}`;
    let width = 0;
    let revision = 0;
    let paint: RenderTask | undefined;
    let text: TextLayer | undefined;

    function cancel() {
      revision++;
      paint?.cancel();
      text?.cancel();
      paint = undefined;
      text = undefined;
    }

    async function draw() {
      const viewport = page.getViewport({ scale: width / base.width });
      const ratio = Math.min(window.devicePixelRatio || 1, 2);
      const canvas = document.createElement("canvas");
      canvas.width = Math.ceil(viewport.width * ratio);
      canvas.height = Math.ceil(viewport.height * ratio);
      canvas.setAttribute("aria-hidden", "true");
      const layer = document.createElement("div");
      layer.className = "textLayer";
      layer.style.setProperty("--total-scale-factor", String(viewport.scale * viewport.userUnit));
      text = new TextLayer({ container: layer, textContentSource: page.streamTextContent(), viewport });
      const task = page.render({
        canvas, viewport, transform: [ratio, 0, 0, ratio, 0, 0],
        annotationMode: AnnotationMode.DISABLE,
      });
      paint = task;
      await Promise.all([task.promise, text.render()]);
      // Commit the matching canvas and text together, never a stale resize.
      if (paint === task) host.replaceChildren(canvas, layer);
    }

    const observer = new ResizeObserver(([entry]) => {
      if (!entry || !host.isConnected) return;
      const next = Math.floor(entry.contentRect.width);
      if (!next || next === width) return;
      width = next;
      cancel();
      const request = revision;
      void draw().catch(() => {
        if (request === revision) fail(true);
      });
    });
    observer.observe(host);
    return () => {
      observer.disconnect();
      cancel();
    };
  }, [page, fail]);

  return <div ref={sheet} className="pdf-sheet" role="group" aria-label={`第 ${page.pageNumber} 页`} />;
}

function Guide({ fail }: { fail: Failure }) {
  const [pages, setPages] = useState<PDFPageProxy[]>([]);
  const [current, setCurrent] = useState(1);
  const [level, setLevel] = useState(1);
  const stage = useRef<HTMLDivElement>(null);
  const anchor = useRef(0);

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    let loading: PDFDocumentLoadingTask | undefined;
    async function open() {
      const response = await fetch(GUIDE, { signal, mode: "same-origin", redirect: "error", credentials: "omit" });
      if (!response.ok) throw new Error("PDF unavailable");
      const data = await response.arrayBuffer();
      if (signal.aborted) return;
      const assets = window.location.origin + "/assets/pdfjs/";
      loading = getDocument({
        data, cMapUrl: assets + "cmaps/", cMapPacked: true, useSystemFonts: false,
        standardFontDataUrl: assets + "standard_fonts/", wasmUrl: assets + "wasm/", iccUrl: assets + "iccs/",
      });
      const doc = await loading.promise;
      if (signal.aborted) return;
      const all = await Promise.all(Array.from({ length: doc.numPages }, (_, i) => doc.getPage(i + 1)));
      if (!signal.aborted) setPages(all);
    }
    void open().catch(() => { if (!signal.aborted) fail(true); });
    return () => {
      controller.abort();
      void loading?.destroy().catch(() => undefined);
    };
  }, [fail]);

  function zoom(next: number) {
    const node = stage.current;
    if (!node || next < 0 || next >= ZOOM.length || next === level) return;
    anchor.current = node.scrollTop / node.scrollHeight;
    setLevel(next);
  }

  useLayoutEffect(() => {
    const node = stage.current;
    if (node) node.scrollTop = node.scrollHeight * anchor.current;
  }, [level]);

  if (!pages.length) return (
    <div className="pdf-status" role="status">
      <LinearProgress aria-label="正在打开预览" />正在载入原件…
    </div>
  );

  return (
    <div className="pdf-reader">
      <div className="pdf-toolbar">
        <span role="status">第 {current} / {pages.length} 页</span>
        <div className="pdf-tools">
          <ButtonBase disabled={level === 0} onClick={() => zoom(level - 1)}>缩小</ButtonBase>
          <ButtonBase title="恢复适合宽度" disabled={level === 1} onClick={() => zoom(1)}>{ZOOM[level]}%</ButtonBase>
          <ButtonBase disabled={level === ZOOM.length - 1} onClick={() => zoom(level + 1)}>放大</ButtonBase>
        </div>
      </div>
      <div
        className="pdf-stage" ref={stage} data-zoom={ZOOM[level]}
        tabIndex={0} role="region" aria-label="PDF 预览区域"
        onScroll={({ currentTarget: node }) => {
          const middle = node.getBoundingClientRect().top + node.clientHeight / 2;
          const index = Array.from(node.children).findIndex(el => el.getBoundingClientRect().bottom >= middle);
          setCurrent(index < 0 ? pages.length : index + 1);
        }}
        onKeyDown={event => {
          if (event.ctrlKey || event.metaKey || event.altKey) return;
          switch (event.key) {
            case "+": case "=": zoom(level + 1); break;
            case "-": zoom(level - 1); break;
            case "0": zoom(1); break;
            default: return;
          }
          event.preventDefault();
        }}
      >
        {pages.map(page => <Page key={page.pageNumber} page={page} fail={fail} />)}
      </div>
    </div>
  );
}

export default function PdfReader({ url, onText }: { url: string; onText: () => void }) {
  const [failed, setFailed] = useState(false);
  if (url === GUIDE && !failed) return <Guide fail={setFailed} />;
  return (
    <div className="pdf-status" role="alert">
      {url === GUIDE ? "预览打开失败，请重试或查看正文。" : "这份材料没有可用的预览，请查看正文。"}
      <div className="pdf-tools">
        {url === GUIDE && <ButtonBase onClick={() => setFailed(false)}>重试</ButtonBase>}
        <ButtonBase onClick={onText}>返回正文</ButtonBase>
      </div>
    </div>
  );
}
