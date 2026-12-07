import { LitElement, css, html, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import { repeat } from "lit/directives/repeat.js";
import {
  getDocument,
  GlobalWorkerOptions,
  type PDFDocumentLoadingTask,
  type PDFDocumentProxy,
  type RenderTask,
} from "pdfjs-dist";
import workerUrl from "pdfjs-dist/build/pdf.worker.min.mjs?url";
import "@material/web/button/text-button.js";
import "@material/web/progress/linear-progress.js";

const CMAP_URL = "/assets/pdfjs/cmaps/";
const STANDARD_FONT_URL = "/assets/pdfjs/standard_fonts/";
const ZOOM_STEPS = [75, 100, 125, 150, 200] as const;

GlobalWorkerOptions.workerSrc = workerUrl;

interface PageSlot {
  number: number;
  baseWidth: number;
  baseHeight: number;
}

@customElement("ustc-pdf-viewer")
export class UstcPdfViewer extends LitElement {
  static styles = css`
    *,
    *::before,
    *::after {
      box-sizing: border-box;
    }
    :host {
      display: flex;
      flex-direction: column;
      flex: 1;
      min-height: 0;
      min-width: 0;
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-on-surface);
    }
    .toolbar {
      flex-shrink: 0;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 6px 10px;
      padding: 6px 10px;
      background: var(--md-sys-color-surface);
      border-bottom: 1px solid var(--md-sys-color-outline-variant);
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
      font-variant-numeric: tabular-nums;
    }
    .toolbar-group {
      display: inline-flex;
      align-items: center;
      gap: 6px;
    }
    .tool-btn {
      border: none;
      border-radius: var(--md-sys-shape-corner-small);
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-primary);
      min-height: 28px;
      padding: 4px 10px;
      font-size: var(--md-sys-typescale-label-medium-size);
      font-weight: 500;
      cursor: pointer;
    }
    @media (pointer: coarse) {
      .tool-btn {
        min-height: 36px;
        padding: 6px 12px;
      }
    }
    .tool-btn:hover:not(:disabled) {
      background: var(--md-sys-color-surface-container-high);
    }
    .tool-btn:disabled {
      color: var(--md-sys-color-outline);
      cursor: not-allowed;
    }
    .tool-btn:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
    }
    .stage {
      flex: 1;
      min-height: 0;
      overflow: auto;
      padding: 12px 12px 20px;
    }
    .stage[data-zoom="75"] .page { width: 75%; }
    .stage[data-zoom="100"] .page { width: 100%; max-width: 860px; }
    .stage[data-zoom="125"] .page { width: 125%; }
    .stage[data-zoom="150"] .page { width: 150%; }
    .stage[data-zoom="200"] .page { width: 200%; }
    .page {
      margin: 0 auto 12px;
      background: var(--md-sys-color-surface);
      box-shadow: var(--ustc-shadow-sheet);
    }
    canvas {
      display: block;
      width: 100%;
      height: auto;
      background: var(--md-sys-color-surface);
    }
    .status-wrap {
      flex: 1;
      min-height: 0;
      display: grid;
      align-content: start;
      gap: 12px;
      padding: 16px;
    }
    .banner {
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-on-surface-variant);
      padding: 12px 14px;
      font-size: var(--md-sys-typescale-body-medium-size);
      line-height: 1.55;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    md-linear-progress {
      width: 100%;
      --md-linear-progress-active-indicator-color: var(--md-sys-color-primary);
    }
  `;

  @property({ type: String }) src = "";
  @property({ type: Boolean }) active = true;

  @state() private status: "idle" | "loading" | "ready" | "error" = "idle";
  @state() private errorMessage = "";
  @state() private pages: PageSlot[] = [];
  @state() private currentPage = 1;
  @state() private zoom: (typeof ZOOM_STEPS)[number] = 100;

  private doc: PDFDocumentProxy | null = null;
  private loadingTask: PDFDocumentLoadingTask | null = null;
  private loadToken = 0;
  private renderGen = 0;
  private renderTasks = new Map<number, RenderTask>();
  private pageObserver: IntersectionObserver | null = null;
  private resizeObserver: ResizeObserver | null = null;
  private observedStage: Element | null = null;
  private lastStageWidth = 0;

  disconnectedCallback(): void {
    super.disconnectedCallback();
    this.loadToken += 1;
    this.teardown();
  }

  updated(changed: Map<string, unknown>): void {
    if (changed.has("src")) void this.load(this.src);
    if (changed.has("active") && this.active) this.lastStageWidth = 0;
    if (this.status === "ready") this.ensureObservers();
    if (this.active && this.status === "ready" && (changed.has("active") || changed.has("zoom"))) this.onStageResize();
  }

  private cancelAllRenders(): void {
    for (const task of this.renderTasks.values()) task.cancel();
    this.renderTasks.clear();
  }

  private teardown(): void {
    this.renderGen += 1;
    this.cancelAllRenders();
    this.pageObserver?.disconnect();
    this.pageObserver = null;
    this.resizeObserver?.disconnect();
    this.resizeObserver = null;
    this.observedStage = null;
    const pending = this.loadingTask;
    this.loadingTask = null;
    const doc = this.doc;
    this.doc = null;
    void pending?.destroy().catch(() => undefined);
    void doc?.destroy().catch(() => undefined);
  }

  private async load(src: string): Promise<void> {
    const token = ++this.loadToken;
    this.teardown();
    this.pages = [];
    this.currentPage = 1;
    this.zoom = 100;
    this.lastStageWidth = 0;
    if (!src) {
      this.status = "error";
      this.errorMessage = "没有可预览的文件。";
      return;
    }
    this.status = "loading";
    this.errorMessage = "";
    try {
      const task = getDocument({
        url: src,
        cMapUrl: CMAP_URL,
        cMapPacked: true,
        standardFontDataUrl: STANDARD_FONT_URL,
        isEvalSupported: false,
        useSystemFonts: false,
      });
      this.loadingTask = task;
      const doc = await task.promise;
      if (token !== this.loadToken) {
        await doc.destroy().catch(() => undefined);
        return;
      }
      this.doc = doc;
      const firstPage = await doc.getPage(1);
      if (token !== this.loadToken) return;
      const firstViewport = firstPage.getViewport({ scale: 1 });
      const baseWidth = Math.max(1, Math.round(firstViewport.width));
      const baseHeight = Math.max(1, Math.round(firstViewport.height));
      firstPage.cleanup();
      const slots: PageSlot[] = [];
      for (let number = 1; number <= doc.numPages; number += 1) {
        slots.push({ number, baseWidth, baseHeight });
      }
      this.pages = slots;
      this.status = "ready";
    } catch (err) {
      if (token !== this.loadToken) return;
      this.status = "error";
      this.errorMessage = describePreviewError(err);
    }
  }

  private ensureObservers(): void {
    const stage = this.renderRoot.querySelector(".stage");
    if (!stage || stage === this.observedStage) return;
    this.pageObserver?.disconnect();
    this.resizeObserver?.disconnect();
    this.observedStage = stage;
    this.pageObserver = new IntersectionObserver(
      (entries) => {
        let best: { page: number; ratio: number } | null = null;
        for (const entry of entries) {
          const pageEl = entry.target as HTMLElement;
          const pageNumber = Number(pageEl.dataset.page);
          if (!pageNumber) continue;
          if (entry.isIntersecting) {
            const canvas = pageEl.querySelector("canvas");
            if (canvas) void this.paint(pageNumber, canvas);
            if (!best || entry.intersectionRatio > best.ratio) best = { page: pageNumber, ratio: entry.intersectionRatio };
          }
        }
        if (best && best.page !== this.currentPage) this.currentPage = best.page;
      },
      { root: stage, rootMargin: "240px 0px", threshold: [0.15, 0.6] },
    );
    for (const pageEl of stage.querySelectorAll(".page")) this.pageObserver.observe(pageEl);
    this.resizeObserver = new ResizeObserver(() => this.onStageResize());
    this.resizeObserver.observe(stage);
    this.onStageResize();
  }

  private onStageResize(): void {
    const stage = this.renderRoot.querySelector(".stage");
    if (!(stage instanceof HTMLElement)) return;
    const width = stage.clientWidth;
    if (width < 2 || width === this.lastStageWidth) return;
    this.lastStageWidth = width;
    this.renderGen += 1;
    this.cancelAllRenders();
    this.clearReady();
    this.paintVisible();
  }

  private clearReady(): void {
    for (const canvas of this.renderRoot.querySelectorAll("canvas")) delete canvas.dataset.ready;
  }

  private paintVisible(): void {
    const stage = this.renderRoot.querySelector(".stage");
    if (!(stage instanceof HTMLElement)) return;
    const bounds = stage.getBoundingClientRect();
    for (const pageEl of stage.querySelectorAll<HTMLElement>(".page")) {
      const rect = pageEl.getBoundingClientRect();
      if (rect.bottom < bounds.top - 240 || rect.top > bounds.bottom + 240) continue;
      const canvas = pageEl.querySelector("canvas");
      const pageNumber = Number(pageEl.dataset.page);
      if (canvas && pageNumber) void this.paint(pageNumber, canvas);
    }
  }

  private async paint(pageNumber: number, canvas: HTMLCanvasElement): Promise<void> {
    const doc = this.doc;
    if (!doc) return;
    const cssWidth = canvas.clientWidth;
    const cssHeight = canvas.clientHeight;
    if (cssWidth < 2 || cssHeight < 2) return;
    const ratio = Math.min(window.devicePixelRatio || 1, 2);
    const targetWidth = Math.floor(cssWidth * ratio);
    if (canvas.dataset.ready === "1" && canvas.width === targetWidth) return;
    const gen = this.renderGen;
    let task: RenderTask | null = null;
    try {
      const page = await doc.getPage(pageNumber);
      if (gen !== this.renderGen || this.doc !== doc) return;
      const base = page.getViewport({ scale: 1 });
      const viewport = page.getViewport({ scale: targetWidth / base.width });
      const context = canvas.getContext("2d");
      if (!context) return;
      canvas.width = Math.floor(viewport.width);
      canvas.height = Math.floor(viewport.height);
      task = page.render({ canvasContext: context, viewport });
      this.renderTasks.get(pageNumber)?.cancel();
      this.renderTasks.set(pageNumber, task);
      await task.promise;
      if (gen === this.renderGen) canvas.dataset.ready = "1";
    } catch (err) {
      const name = err instanceof Error ? err.name : "";
      if (name !== "RenderingCancelledException" && gen === this.renderGen && pageNumber === 1) {
        this.status = "error";
        this.errorMessage = describePreviewError(err);
      }
    } finally {
      if (task && this.renderTasks.get(pageNumber) === task) {
        this.renderTasks.delete(pageNumber);
      }
    }
  }

  private setZoom(next: (typeof ZOOM_STEPS)[number]): void {
    if (next === this.zoom) return;
    this.zoom = next;
    this.renderGen += 1;
    this.cancelAllRenders();
    this.clearReady();
    void this.updateComplete.then(() => this.paintVisible());
  }

  private onKeyDown = (e: KeyboardEvent): void => {
    if (e.key === "+" || e.key === "=") {
      e.preventDefault();
      this.shiftZoom(1);
    } else if (e.key === "-") {
      e.preventDefault();
      this.shiftZoom(-1);
    } else if (e.key === "0") {
      e.preventDefault();
      this.setZoom(100);
    }
  };

  private shiftZoom(direction: -1 | 1): void {
    const index = ZOOM_STEPS.indexOf(this.zoom);
    const next = ZOOM_STEPS[index + direction];
    if (next) this.setZoom(next);
  }

  render() {
    if (this.status === "loading" || this.status === "idle") {
      return html`
        <div class="status-wrap" aria-busy="true">
          <md-linear-progress indeterminate aria-label="正在打开预览"></md-linear-progress>
          <div class="banner">正在载入原件…</div>
        </div>
      `;
    }
    if (this.status === "error") {
      return html`
        <div class="status-wrap">
          <div class="banner" role="alert">
            <span>${this.errorMessage}</span>
            ${this.src
              ? html`<button type="button" class="tool-btn" @click=${() => void this.load(this.src)}>重试</button>`
              : nothing}
          </div>
        </div>
      `;
    }
    const zoomIndex = ZOOM_STEPS.indexOf(this.zoom);
    return html`
      <div class="toolbar">
        <span>第 ${this.currentPage} / ${this.pages.length} 页</span>
        <div class="toolbar-group">
          <button type="button" class="tool-btn" aria-label="缩小" ?disabled=${zoomIndex <= 0} @click=${() => this.shiftZoom(-1)}>缩小</button>
          <button type="button" class="tool-btn" title="恢复适合宽度" ?disabled=${this.zoom === 100} @click=${() => this.setZoom(100)}>${this.zoom}%</button>
          <button
            type="button"
            class="tool-btn"
            aria-label="放大"
            ?disabled=${zoomIndex >= ZOOM_STEPS.length - 1}
            @click=${() => this.shiftZoom(1)}
          >
            放大
          </button>
        </div>
      </div>
      <div class="stage" tabindex="0" aria-label="PDF 预览区域" @keydown=${this.onKeyDown} data-zoom=${String(this.zoom)}>
        ${repeat(
          this.pages,
          (page) => page.number,
          (page) => html`
            <div class="page" data-page=${page.number}>
              <canvas
                width=${page.baseWidth}
                height=${page.baseHeight}
                aria-label=${`第 ${page.number} 页`}
              ></canvas>
            </div>
          `,
        )}
      </div>
    `;
  }
}

function describePreviewError(err: unknown): string {
  const name = err instanceof Error ? err.name : "";
  if (name === "PasswordException") return "这份 PDF 设有打开密码。请下载原件，或到官网查看。";
  if (name === "InvalidPDFException") return "预览文件已损坏，或返回的内容不是 PDF。请下载原件，或到官网查看。";
  if (name === "MissingPDFException") return "本地没有这份预览文件。请下载原件，或到官网查看。";
  if (name === "UnexpectedResponseException") return "预览没有成功打开。请重试，或下载原件、到官网查看。";
  return "预览没有成功打开。请重试，或下载原件、到官网查看。";
}
