import { LitElement, css, html, nothing, type TemplateResult } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { MdTabs } from "@material/web/tabs/tabs.js";
import "@material/web/button/filled-tonal-button.js";
import "@material/web/button/outlined-button.js";
import "@material/web/button/text-button.js";
import "@material/web/chips/assist-chip.js";
import "@material/web/chips/chip-set.js";
import "@material/web/iconbutton/icon-button.js";
import "@material/web/progress/linear-progress.js";
import "@material/web/tabs/primary-tab.js";
import "@material/web/tabs/tabs.js";
import {
  DOC_KIND_LABELS,
  analyzeDocument,
  askDocument,
  formatBytes,
  formatDocType,
} from "../api";
import { renderHighlighted } from "../lib/highlight";
import {
  iconArrowBack,
  iconClock,
  iconClose,
  iconDownload,
  iconFullScreen,
  iconOpenInNew,
  iconSparkle,
} from "../lib/icons";
import { normalizeReading } from "../lib/reading";
import { dedupeRelations, formatUserError } from "../lib/view-model";
import "./ustc-pdf-viewer";
import type {
  BackendMode,
  BodyHighlightTarget,
  DocAnalyzeResponse,
  DocAskResponse,
  DocumentItem,
  SynthesisCitation,
} from "../types";

@customElement("ustc-doc-inspector")
export class UstcDocInspector extends LitElement {
  static styles = css`
    *,
    *::before,
    *::after {
      box-sizing: border-box;
    }
    :host {
      display: block;
      height: 100%;
      min-height: 0;
    }
    :host([hidden]) {
      display: none;
    }
    .outer {
      height: 100%;
      min-height: 0;
      display: flex;
      flex-direction: column;
      background: var(--md-sys-color-surface-container);
      padding: 12px;
    }
    @media (max-width: 1023px) {
      .outer {
        padding: 0;
        background: var(--md-sys-color-surface);
      }
    }
    .sheet {
      flex: 1;
      min-height: 0;
      display: flex;
      flex-direction: column;
      background: var(--md-sys-color-surface);
      border-radius: var(--md-sys-shape-corner-extra-large);
      box-shadow: var(--ustc-shadow-sheet);
      overflow: hidden;
    }
    @media (max-width: 1023px) {
      .sheet {
        border-radius: var(--md-sys-shape-corner-none);
        box-shadow: none;
      }
    }
    .header {
      flex-shrink: 0;
      padding: 14px 18px 0;
      border-bottom: 1px solid var(--md-sys-color-outline-variant);
    }
    .back-row {
      margin-bottom: 6px;
    }
    .title-row {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
    }
    h2 {
      margin: 0;
      font-family: var(--ustc-font-serif);
      font-size: var(--md-sys-typescale-title-large-size);
      font-weight: 700;
      line-height: 1.4;
      color: var(--md-sys-color-on-surface);
    }
    .win-actions {
      display: flex;
      align-items: center;
      gap: 4px;
      flex-shrink: 0;
    }
    .meta-line {
      margin: 6px 0 0;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 4px 10px;
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
      font-variant-numeric: tabular-nums;
    }
    mark {
      background-color: var(--ustc-mark-bg);
      color: var(--ustc-mark-fg);
      border-radius: var(--md-sys-shape-corner-extra-small);
      padding: 0 2px;
    }
    mark.hit-current {
      background-color: var(--ustc-mark-active-bg);
      color: var(--ustc-mark-active-fg);
    }
    .nav-bar {
      display: flex;
      flex-wrap: wrap;
      align-items: flex-end;
      justify-content: space-between;
      gap: 8px;
      margin-top: 8px;
    }
    md-tabs {
      --md-primary-tab-container-color: transparent;
      --md-primary-tab-container-height: 40px;
      --md-primary-tab-label-text-size: var(--md-sys-typescale-label-large-size);
      --md-primary-tab-active-label-text-color: var(--md-sys-color-primary);
      --md-primary-tab-inactive-label-text-color: var(--md-sys-color-on-surface-variant);
      --md-primary-tab-active-indicator-color: var(--md-sys-color-primary);
      --md-divider-thickness: 0px;
      --md-divider-color: transparent;
      display: inline-flex;
    }
    md-primary-tab {
      flex: 0 0 auto;
      padding-inline: 12px;
      white-space: nowrap;
    }
    .doc-links {
      display: flex;
      align-items: center;
      gap: 8px;
      align-self: center;
      padding: 4px 0;
    }
    .body-scroll {
      flex: 1;
      min-height: 0;
      overflow-y: auto;
      padding: 16px 20px 24px;
      display: flex;
      flex-direction: column;
      gap: 16px;
    }
    .body-scroll.pdf-mode {
      padding: 0;
      overflow: hidden;
      gap: 0;
    }
    .speed-card {
      background: var(--md-sys-color-surface-container-low);
      border-radius: var(--md-sys-shape-corner-large);
      padding: 14px 16px;
      font-size: var(--md-sys-typescale-body-medium-size);
    }
    .speed-card details > summary {
      cursor: pointer;
      list-style: none;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      font-weight: 600;
      color: var(--md-sys-color-on-surface);
    }
    .speed-card details > summary::-webkit-details-marker {
      display: none;
    }
    .summary-left {
      display: inline-flex;
      align-items: center;
      gap: 6px;
    }
    .sparkle {
      display: inline-flex;
      color: var(--md-sys-color-primary);
    }
    .speed-body {
      margin-top: 10px;
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 10px;
      min-width: 0;
    }
    .overview-text {
      margin: 0;
      color: var(--md-sys-color-on-surface);
      line-height: 1.6;
    }
    .banner-note {
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface-container);
      padding: 10px 12px;
      font-size: var(--md-sys-typescale-body-medium-size);
      color: var(--md-sys-color-on-surface-variant);
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .banner-actions {
      display: inline-flex;
      align-items: center;
      gap: 12px;
      flex-shrink: 0;
    }
    .banner-note.primary {
      background: var(--md-sys-color-primary-container);
      color: var(--md-sys-color-on-primary-container);
    }
    .clause-list {
      list-style: none;
      margin: 0;
      padding: 0;
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 6px;
      min-width: 0;
    }
    .clause-btn {
      width: 100%;
      border: none;
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface);
      padding: 9px 12px;
      text-align: left;
      cursor: pointer;
      display: flex;
      align-items: flex-start;
      gap: 8px;
      color: var(--md-sys-color-on-surface);
      transition:
        background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard),
        color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    .clause-btn:hover {
      background: var(--md-sys-color-surface-container-high);
    }
    .clause-btn.active {
      background: var(--md-sys-color-primary-container);
      color: var(--md-sys-color-on-primary-container);
    }
    .clause-tag {
      flex-shrink: 0;
      border-radius: var(--md-sys-shape-corner-small);
      background: var(--md-sys-color-surface-container);
      color: var(--md-sys-color-primary);
      padding: 2px 7px;
      font-size: var(--md-sys-typescale-label-medium-size);
      font-weight: 600;
    }
    .clause-quote {
      flex: 1;
      font-size: var(--md-sys-typescale-body-medium-size);
      line-height: 1.55;
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }
    .inline-pills {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      min-width: 0;
      max-width: 100%;
    }
    .mini-pill {
      border: none;
      border-radius: var(--md-sys-shape-corner-full);
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-primary);
      padding: 4px 10px;
      font-size: var(--md-sys-typescale-label-medium-size);
      max-width: 100%;
      min-width: 0;
      overflow: hidden;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 5px;
      font-variant-numeric: tabular-nums;
      text-decoration: none;
      transition: background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    .mini-pill svg {
      flex-shrink: 0;
    }
    .mini-pill span {
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .mini-pill:hover {
      background: var(--md-sys-color-surface-container-high);
      text-decoration: underline;
    }
    .ask-box {
      border-radius: var(--md-sys-shape-corner-large);
      background: var(--md-sys-color-surface-container-low);
      padding: 12px 14px;
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 10px;
      min-width: 0;
    }
    .ask-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
      font-size: var(--md-sys-typescale-title-small-size);
      font-weight: 600;
    }
    md-chip-set {
      --md-assist-chip-container-height: 30px;
      --md-assist-chip-label-text-size: var(--md-sys-typescale-label-medium-size);
    }
    .ask-form {
      display: flex;
      align-items: center;
      gap: 8px;
    }
    .ask-input {
      flex: 1;
      min-width: 0;
      height: 36px;
      border-radius: var(--md-sys-shape-corner-full);
      border: 1px solid var(--md-sys-color-outline-variant);
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-on-surface);
      padding: 0 14px;
      font-size: var(--md-sys-typescale-body-medium-size);
      transition: border-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    .ask-input:focus-visible {
      outline: none;
      border-color: var(--md-sys-color-primary);
      box-shadow: inset 0 0 0 1px var(--md-sys-color-primary);
    }
    .ask-answer {
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface);
      padding: 12px 14px;
      font-size: var(--md-sys-typescale-body-medium-size);
      display: grid;
      gap: 8px;
    }
    .ask-cits {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }
    .reading-article {
      width: 100%;
      max-width: 38em;
      min-width: 0;
      overflow-wrap: anywhere;
      word-break: break-word;
      font-family: var(--ustc-font-serif);
      font-size: var(--md-sys-typescale-body-large-size);
      line-height: 1.9;
      color: var(--md-sys-color-on-surface);
    }
    .reading-article p {
      margin: 0 0 0.85em;
      overflow-wrap: anywhere;
      word-break: break-word;
    }
    .reading-heading {
      margin: 1.2em 0 0.45em;
      font-family: var(--ustc-font-sans);
      font-size: var(--md-sys-typescale-title-medium-size);
      font-weight: 600;
      color: var(--md-sys-color-on-surface);
    }
    .reading-nav {
      margin-bottom: 12px;
      font-family: var(--ustc-font-sans);
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
    }
    .reading-cells {
      display: flex;
      flex-wrap: wrap;
      gap: 4px 16px;
      margin: 8px 0;
      font-size: var(--md-sys-typescale-body-medium-size);
      color: var(--md-sys-color-on-surface-variant);
    }
    .reading-fields {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      margin: 6px 0 8px;
      font-family: var(--ustc-font-sans);
    }
    .field-chip {
      display: inline-flex;
      align-items: center;
      padding: 3px 9px;
      border-radius: var(--md-sys-shape-corner-small);
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-on-surface);
      font-size: var(--md-sys-typescale-body-medium-size);
      line-height: 1.45;
    }
    .reading-placeholder {
      margin: 6px 0 10px;
      padding: 6px 10px;
      border-radius: var(--md-sys-shape-corner-small);
      background: var(--md-sys-color-surface-container-low);
      font-family: var(--ustc-font-sans);
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
      font-variant-numeric: tabular-nums;
    }
    .reading-meta {
      margin: 0 0 6px;
      font-family: var(--ustc-font-sans);
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
    }
    .reading-sign {
      margin: 16px 0 8px;
      text-align: right;
    }
    .reading-footer {
      margin-top: 16px;
      font-family: var(--ustc-font-sans);
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
    }
    .raw-body {
      max-width: 40em;
      white-space: pre-wrap;
      word-break: break-word;
      font-family: var(--ustc-font-serif);
      font-size: var(--md-sys-typescale-body-large-size);
      line-height: 1.88;
      color: var(--md-sys-color-on-surface);
    }
    .active-highlight {
      display: inline-block;
      border-radius: var(--md-sys-shape-corner-small);
      background: var(--md-sys-color-primary-container);
      color: var(--md-sys-color-on-primary-container);
      padding: 4px 10px;
      margin: 4px 0;
      box-shadow: 0 0 0 1px var(--md-sys-color-primary);
    }
    .highlight-pill {
      display: inline-flex;
      align-items: center;
      margin-right: 8px;
      padding: 1px 8px;
      border-radius: var(--md-sys-shape-corner-full);
      background: var(--md-sys-color-primary);
      color: var(--md-sys-color-on-primary);
      font-family: var(--ustc-font-sans);
      font-size: var(--md-sys-typescale-label-medium-size);
      font-weight: 600;
    }
    .table-wrap {
      width: 100%;
      overflow-x: auto;
      margin: 10px 0;
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface-container-low);
    }
    .reading-table {
      width: 100%;
      border-collapse: collapse;
      font-family: var(--ustc-font-sans);
      font-size: var(--md-sys-typescale-body-medium-size);
      line-height: 1.5;
      color: var(--md-sys-color-on-surface);
    }
    .reading-table td {
      padding: 7px 10px;
      border-bottom: 1px solid var(--md-sys-color-outline-variant);
      vertical-align: top;
      min-width: 72px;
    }
    .reading-table tr:last-child td {
      border-bottom: none;
    }
    .reading-table tr.head-row td {
      font-weight: 600;
      background: var(--md-sys-color-surface-container);
    }
    .pdf-assist {
      flex-shrink: 0;
      padding: 8px 14px;
      background: var(--md-sys-color-surface);
      border-bottom: 1px solid var(--md-sys-color-outline-variant);
    }
    .pdf-assist .speed-body {
      max-height: 36vh;
      overflow-y: auto;
      overflow-x: hidden;
      padding-right: 2px;
    }
    @media (max-width: 1023px) {
      .pdf-assist .speed-body {
        max-height: 28vh;
      }
    }
    .pdf-slot {
      flex: 1;
      min-height: 0;
      min-width: 0;
      display: flex;
      flex-direction: column;
    }
    .pdf-slot.is-hidden {
      display: none;
    }
    .access-note {
      margin: 8px 0 0;
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-on-surface-variant);
      padding: 8px 10px;
      font-size: var(--md-sys-typescale-body-small-size);
      line-height: 1.5;
    }
    .relations-list {
      display: grid;
      gap: 12px;
      font-size: var(--md-sys-typescale-body-medium-size);
    }
    .rel-card {
      background: var(--md-sys-color-surface-container-low);
      border-radius: var(--md-sys-shape-corner-medium);
      padding: 12px 14px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }
    .footer-bar {
      flex-shrink: 0;
      border-top: 1px solid var(--md-sys-color-outline-variant);
      padding: 8px 18px;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px 14px;
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
      font-variant-numeric: tabular-nums;
    }
    .footer-meta,
    .footer-tools,
    .hit-nav {
      display: inline-flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px 10px;
    }
    .hit-btn {
      border: none;
      border-radius: var(--md-sys-shape-corner-small);
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-primary);
      min-height: 28px;
      padding: 4px 10px;
      font-size: var(--md-sys-typescale-label-medium-size);
      font-weight: 500;
      cursor: pointer;
      transition: background-color var(--md-sys-motion-duration-short2) var(--md-sys-motion-easing-standard);
    }
    @media (pointer: coarse) {
      .hit-btn,
      .mini-pill {
        min-height: 36px;
      }
    }
    .hit-btn:hover {
      background: var(--md-sys-color-surface-container-high);
    }
    .link-btn {
      background: none;
      border: none;
      padding: 0;
      cursor: pointer;
      color: var(--md-sys-color-primary);
      font-size: inherit;
      font-weight: 600;
      text-align: left;
    }
    .link-btn:hover:not(:disabled) {
      text-decoration: underline;
    }
    .link-btn:disabled {
      color: var(--md-sys-color-on-surface-variant);
      opacity: 0.45;
      cursor: not-allowed;
      text-decoration: none;
    }
    .clause-btn:focus-visible,
    .mini-pill:focus-visible,
    .link-btn:focus-visible,
    .hit-btn:focus-visible,
    .speed-card details > summary:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
      border-radius: var(--md-sys-shape-corner-extra-small);
    }
    .banner-note.error {
      background: var(--md-sys-color-error-container);
      color: var(--md-sys-color-on-error-container);
    }
    .doc-error-box {
      padding: 24px 20px;
      display: grid;
      gap: 12px;
      justify-items: start;
      font-size: var(--md-sys-typescale-body-medium-size);
    }
    .doc-error-card {
      width: 100%;
      border-radius: var(--md-sys-shape-corner-large);
      background: var(--md-sys-color-error-container);
      color: var(--md-sys-color-on-error-container);
      padding: 16px 18px;
      display: grid;
      gap: 10px;
    }
    .doc-error-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }
    .btn-icon {
      display: inline-flex;
      margin-right: 4px;
      vertical-align: middle;
    }
    .desktop-only {
      display: inline-flex;
    }
    .mobile-only {
      display: none;
    }
    @media (max-width: 1023px) {
      .desktop-only {
        display: none;
      }
      .mobile-only {
        display: inline;
      }
    }
    .shimmer-box {
      padding: 20px;
      display: grid;
      gap: 12px;
    }
    .shimmer {
      height: 14px;
      border-radius: 6px;
      background: var(--md-sys-color-surface-container-high);
    }
    .shimmer.w80 { width: 80%; }
    .shimmer.w50 { width: 50%; }
    .shimmer.tall { height: 180px; border-radius: 12px; }
    md-linear-progress {
      width: 100%;
      --md-linear-progress-active-indicator-color: var(--md-sys-color-primary);
    }
  `;

  @property({ type: Object }) doc: DocumentItem | null = null;
  @property({ type: Boolean }) loading = false;
  @property({ type: String }) error: string | null = null;
  @property({ type: String }) activeTab: "text" | "pdf" | "relations" = "text";
  @property({ type: Boolean }) focusMode = false;
  @property({ type: Boolean }) modalOverlayOpen = false;
  @property({ type: Boolean }) canGoBack = false;
  @property({ type: Boolean }) llmConfigured = false;
  @property({ type: String }) backend: BackendMode = "auto";
  @property({ type: Object }) activeCitation: SynthesisCitation | null = null;
  @property({ type: Array }) searchTerms: string[] = [];

  @state() private analysis: DocAnalyzeResponse | null = null;
  @state() private analysisLoading = false;
  @state() private analysisError: string | null = null;

  @state() private questionInput = "";
  @state() private askData: DocAskResponse | null = null;
  @state() private askLoading = false;
  @state() private askError: string | null = null;

  @state() private customHighlight: BodyHighlightTarget | null = null;
  @state() private showRawText = false;
  @state() private hitCount = 0;
  @state() private activeHitIdx = 0;
  @state() private assistOpen = false;

  private analyzeAbort?: AbortController;
  private askAbort?: AbortController;
  private lastScrolledKey = "";

  connectedCallback(): void {
    super.connectedCallback();
    window.addEventListener("keydown", this.onReaderKeydown);
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    window.removeEventListener("keydown", this.onReaderKeydown);
    this.analyzeAbort?.abort();
    this.askAbort?.abort();
  }

  private onReaderKeydown = (e: KeyboardEvent): void => {
    if (!this.doc || this.modalOverlayOpen || this.hitCount === 0) return;
    if (this.getEffectiveHighlight() !== null) return;
    if (this.renderRoot.querySelector(".body-scroll.pdf-mode, .relations-list")) return;
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    const path = e.composedPath();
    const inInput = path.some(
      (node) =>
        node instanceof HTMLElement &&
        (node.tagName === "INPUT" ||
          node.tagName === "TEXTAREA" ||
          node.tagName === "SELECT" ||
          node.isContentEditable),
    );
    if (inInput) return;
    if (e.key === "n") {
      e.preventDefault();
      this.stepHit(1);
    } else if (e.key === "N") {
      e.preventDefault();
      this.stepHit(-1);
    }
  };

  private syncMarkCountAndStyle(scrollActive: boolean): void {
    const marks = Array.from(this.renderRoot.querySelectorAll<HTMLElement>(".body-scroll mark"));
    if (marks.length !== this.hitCount) {
      this.hitCount = marks.length;
    }
    const clampedIdx = marks.length > 0 ? Math.min(this.activeHitIdx, marks.length - 1) : 0;
    if (clampedIdx !== this.activeHitIdx) {
      this.activeHitIdx = clampedIdx;
    }
    marks.forEach((el, i) => {
      el.classList.toggle("hit-current", i === clampedIdx);
    });
    if (scrollActive && marks[clampedIdx]) {
      marks[clampedIdx].scrollIntoView({ block: "center", behavior: "smooth" });
    }
  }

  private stepHit(delta: number): void {
    if (this.hitCount <= 0) return;
    this.activeHitIdx = (this.activeHitIdx + delta + this.hitCount) % this.hitCount;
    void this.updateComplete.then(() => {
      this.syncMarkCountAndStyle(true);
    });
  }

  private clearActiveAnchor(restoreFormatted = true): void {
    this.customHighlight = null;
    if (restoreFormatted) {
      this.showRawText = false;
    }
    this.dispatchEvent(new CustomEvent("clear-citation", { bubbles: true, composed: true }));
  }

  updated(changed: Map<string, unknown>): void {
    if (changed.has("doc")) {
      const prev = changed.get("doc") as DocumentItem | null | undefined;
      if (prev?.doc_id !== this.doc?.doc_id) {
        this.customHighlight = null;
        this.askData = null;
        this.askError = null;
        this.questionInput = "";
        this.showRawText = false;
        this.hitCount = 0;
        this.activeHitIdx = 0;
        this.assistOpen = false;
        this.lastScrolledKey = "";
        if (this.doc) {
          void this.loadAnalysis(this.doc.doc_id);
        } else {
          this.analyzeAbort?.abort();
          this.analysis = null;
          this.analysisLoading = false;
          this.analysisError = null;
        }
      }
    }

    if (changed.has("activeCitation") && this.activeCitation && this.doc?.doc_id === this.activeCitation.doc_id) {
      this.customHighlight = null;
    }

    const activeTarget = this.getEffectiveHighlight();
    if (activeTarget && this.doc) {
      const key = `${this.doc.doc_id}:${activeTarget.charStart}:${activeTarget.charEnd}:${activeTarget.label}`;
      if (key !== this.lastScrolledKey) {
        this.lastScrolledKey = key;
        window.requestAnimationFrame(() => {
          const markEl = this.renderRoot.querySelector("[data-active-highlight='true']");
          markEl?.scrollIntoView({ block: "center", behavior: "smooth" });
        });
      }
    }

    if (
      changed.has("doc") ||
      changed.has("searchTerms") ||
      changed.has("showRawText") ||
      changed.has("activeTab") ||
      changed.has("customHighlight") ||
      changed.has("activeCitation")
    ) {
      this.syncMarkCountAndStyle(false);
    }
  }

  private async loadAnalysis(docId: string): Promise<void> {
    this.analyzeAbort?.abort();
    const ctrl = new AbortController();
    this.analyzeAbort = ctrl;
    this.analysisLoading = true;
    this.analysisError = null;
    this.analysis = null;
    try {
      const res = await analyzeDocument(docId, this.backend, ctrl.signal);
      if (ctrl.signal.aborted) return;
      this.analysis = res;
    } catch (err) {
      if (ctrl.signal.aborted) return;
      this.analysisError = err instanceof Error ? err.message : "文档速读加载失败";
    } finally {
      if (this.analyzeAbort === ctrl) {
        this.analysisLoading = false;
      }
    }
  }

  private async submitQuestion(qText: string, mode: "extractive" | "llm" = "extractive"): Promise<void> {
    if (!this.doc) return;
    const trimmed = qText.trim();
    if (!trimmed) return;
    this.askAbort?.abort();
    const ctrl = new AbortController();
    this.askAbort = ctrl;
    this.questionInput = trimmed;
    this.askLoading = true;
    this.askError = null;
    try {
      const res = await askDocument(
        this.doc.doc_id,
        { question: trimmed, mode, backend: this.backend, top_k: 4 },
        ctrl.signal,
      );
      if (ctrl.signal.aborted) return;
      this.askData = res;
      if (res.citations.length > 0) {
        const first = res.citations[0];
        this.jumpToHighlight(`追问 [${first.index}]`, first.quote, first.char_start, first.char_end);
      }
    } catch (err) {
      if (ctrl.signal.aborted) return;
      this.askError = err instanceof Error ? err.message : "局部追问失败";
    } finally {
      if (this.askAbort === ctrl) {
        this.askLoading = false;
      }
    }
  }

  private jumpToHighlight(label: string, quote: string, charStart: number, charEnd: number): void {
    this.customHighlight = { label, quote, charStart, charEnd };
    this.showRawText = true;
    if (this.activeTab !== "text") {
      this.emitTabChange("text");
    }
  }

  private getEffectiveHighlight(): BodyHighlightTarget | null {
    if (this.customHighlight) return this.customHighlight;
    if (this.doc && this.activeCitation && this.activeCitation.doc_id === this.doc.doc_id) {
      return {
        label: `引用 [${this.activeCitation.index}]`,
        quote: this.activeCitation.quote,
        charStart: this.activeCitation.char_start,
        charEnd: this.activeCitation.char_end,
      };
    }
    return null;
  }

  private emitTabChange(tab: "text" | "pdf" | "relations"): void {
    this.dispatchEvent(new CustomEvent("tab-change", { detail: { tab }, bubbles: true, composed: true }));
  }

  private emitOpenDocId(docId: string, preferredTab: "text" | "pdf" | "relations" = "text"): void {
    this.dispatchEvent(
      new CustomEvent("open-doc-id", { detail: { docId, preferredTab }, bubbles: true, composed: true }),
    );
  }

  private renderExactBody(body: string, highlightTarget: BodyHighlightTarget | null): TemplateResult {
    const normalized = body.replace(/\r\n/g, "\n");
    if (highlightTarget) {
      let start = highlightTarget.charStart;
      let end = highlightTarget.charEnd;
      const sliced = normalized.slice(start, end);
      if (!sliced || !sliced.includes(highlightTarget.quote.slice(0, 10))) {
        const idx = normalized.indexOf(highlightTarget.quote);
        if (idx >= 0) {
          start = idx;
          end = idx + highlightTarget.quote.length;
        } else {
          start = -1;
        }
      }
      if (start >= 0 && end > start) {
        return html`
          <div class="raw-body">
            <span>${normalized.slice(0, start)}</span><span
              class="active-highlight"
              data-active-highlight="true"
            ><span class="highlight-pill">${highlightTarget.label}</span>${normalized.slice(start, end)}</span><span>${normalized.slice(end)}</span>
          </div>
        `;
      }
    }
    return html`<div class="raw-body">${renderHighlighted(normalized, this.searchTerms)}</div>`;
  }

  private renderNormalizedBody(body: string, title: string, docType?: string): TemplateResult {
    const blocks = normalizeReading(body, title, docType);
    return html`
      <article class="reading-article">
        ${blocks.map((blk) => {
          switch (blk.kind) {
            case "nav":
              return html`
                <details class="reading-nav">
                  <summary>网页导航（${blk.items.length} 项）</summary>
                  <div>${blk.items.join(" · ")}</div>
                </details>
              `;
            case "cells":
              return html`<div class="reading-cells">${blk.items.map((x) => html`<span>${x}</span>`)}</div>`;
            case "fields":
              return html`
                <div class="reading-fields">
                  ${blk.items.map((x) => html`<span class="field-chip">${renderHighlighted(x, this.searchTerms)}</span>`)}
                </div>
              `;
            case "placeholder":
              return html`<div class="reading-placeholder">${blk.text}</div>`;
            case "table":
              return html`
                <div class="table-wrap">
                  <table class="reading-table">
                    <tbody>
                      ${blk.rows.map(
                        (row, rIdx) => html`
                          <tr class=${rIdx === 0 ? "head-row" : ""}>
                            ${row.map((cell) => html`<td>${renderHighlighted(cell, this.searchTerms)}</td>`)}
                          </tr>
                        `,
                      )}
                    </tbody>
                  </table>
                </div>
              `;
            case "meta":
              return html`<p class="reading-meta">${blk.text}</p>`;
            case "heading":
              return html`<h3 class="reading-heading">${renderHighlighted(blk.text, this.searchTerms)}</h3>`;
            case "attachment":
              return html`<p><strong>${blk.label}：</strong>${blk.title}</p>`;
            case "sign":
              return html`<div class="reading-sign">${blk.lines.map((l) => html`<div>${l}</div>`)}</div>`;
            case "footer":
              return html`<p class="reading-footer">${blk.text}</p>`;
            case "para":
              return html`<p>${renderHighlighted(blk.text, this.searchTerms)}</p>`;
          }
        })}
      </article>
    `;
  }

  private renderAskBox(): TemplateResult | typeof nothing {
    if (!this.analysis || this.analysis.status_note) return nothing;
    return html`
      <div class="ask-box">
        <div class="ask-head">
          <span>文档内提问</span>
          ${this.llmConfigured
            ? html`
                <button
                  type="button"
                  class="link-btn"
                  ?disabled=${this.askLoading || !this.questionInput.trim()}
                  @click=${() => void this.submitQuestion(this.questionInput, "llm")}
                >
                  AI 整理
                </button>
              `
            : nothing}
        </div>

        ${this.analysis.suggested_questions.length > 0
          ? html`
              <md-chip-set aria-label="推荐追问问题">
                ${this.analysis.suggested_questions.map(
                  (sq) => html`
                    <md-assist-chip
                      label=${sq}
                      @click=${() => void this.submitQuestion(sq, "extractive")}
                    ></md-assist-chip>
                  `,
                )}
              </md-chip-set>
            `
          : nothing}

        <form
          class="ask-form"
          @submit=${(e: Event) => {
            e.preventDefault();
            void this.submitQuestion(this.questionInput, "extractive");
          }}
        >
          <input
            class="ask-input"
            type="text"
            aria-label="针对当前文档提问"
            placeholder="输入问题，定位本文段落…"
            .value=${this.questionInput}
            @input=${(e: Event) => {
              this.questionInput = (e.target as HTMLInputElement).value;
            }}
          />
          <md-filled-tonal-button type="submit" ?disabled=${this.askLoading}>
            提问
          </md-filled-tonal-button>
        </form>

        ${this.askLoading ? html`<md-linear-progress indeterminate aria-label="检索本篇出处"></md-linear-progress>` : nothing}
        ${this.askError
          ? html`
              <div class="banner-note error" role="alert">
                <span>局部追问失败：${this.askError}</span>
                <button
                  type="button"
                  class="link-btn"
                  @click=${() => void this.submitQuestion(this.questionInput, "extractive")}
                >
                  重试
                </button>
              </div>
            `
          : nothing}
        ${this.askData && !this.askLoading
          ? html`
              <div class="ask-answer">
                ${this.askData.low_relevance_warning
                  ? html`<div class="meta-line">${this.askData.low_relevance_warning}</div>`
                  : nothing}
                ${this.askData.citations.length > 0
                  ? html`
                      <div class="ask-cits">
                        ${this.askData.citations.map(
                          (c) => html`
                            <button
                              type="button"
                              class="mini-pill"
                              @click=${() =>
                                this.jumpToHighlight(
                                  `出处 [${c.index}]`,
                                  c.quote,
                                  c.char_start,
                                  c.char_end,
                                )}
                            >
                              [${c.index}] 第 ${c.paragraph_index + 1} 段：${c.quote.slice(0, 36)}…
                            </button>
                          `,
                        )}
                      </div>
                    `
                  : html`<div class="meta-line">本文未检索到匹配该问题的原文句子。</div>`}
              </div>
            `
          : nothing}
      </div>
    `;
  }

  private renderSpeedCard(
    canPreviewPdf: boolean,
    activeHighlight: BodyHighlightTarget | null,
    includeAskBox = false,
  ): TemplateResult {
    return html`
      <div class="speed-card">
        <details
          ?open=${this.assistOpen}
          @toggle=${(e: Event) => {
            this.assistOpen = (e.currentTarget as HTMLDetailsElement).open;
          }}
        >
          <summary>
            <span class="summary-left">
              <span class="sparkle">${iconSparkle()}</span>
              <span>本文速读</span>
            </span>
            <span class="meta-line">
              ${this.analysisLoading
                ? "正在解析…"
                : this.analysis
                  ? `${this.analysis.key_clauses.length} 条要点`
                  : ""}
            </span>
          </summary>

          <div class="speed-body">
            ${this.analysisLoading
              ? html`<md-linear-progress indeterminate aria-label="生成速读卡"></md-linear-progress>`
              : nothing}
            ${this.analysisError
              ? html`
                  <div class="banner-note error" role="alert">
                    <span>速读卡加载失败：${this.analysisError}</span>
                    ${this.doc
                      ? html`
                          <button
                            type="button"
                            class="link-btn"
                            @click=${() => this.doc && void this.loadAnalysis(this.doc.doc_id)}
                          >
                            重试
                          </button>
                        `
                      : nothing}
                  </div>
                `
              : nothing}
            ${this.analysis
              ? html`
                  <p class="overview-text">${this.analysis.overview}</p>
                  ${this.analysis.status_note
                    ? html`
                        <div class="banner-note">
                          <span>${this.analysis.status_note}</span>
                          ${canPreviewPdf
                            ? html`
                                <button
                                  type="button"
                                  class="link-btn"
                                  @click=${() => this.emitTabChange("pdf")}
                                >
                                  切回原件预览
                                </button>
                              `
                            : nothing}
                        </div>
                      `
                    : nothing}

                  ${this.analysis.deadlines.length > 0
                    ? html`
                        <div class="inline-pills">
                          ${this.analysis.deadlines.map(
                            (dl) => html`
                              <button
                                type="button"
                                class="mini-pill"
                                title="点击定位到正文截止时间"
                                @click=${() =>
                                  this.jumpToHighlight(
                                    "时间节点",
                                    dl.quote,
                                    dl.char_start,
                                    dl.char_end,
                                  )}
                              >
                                ${iconClock()}
                                <span>${dl.text}</span>
                              </button>
                            `,
                          )}
                        </div>
                      `
                    : nothing}

                  ${this.analysis.forms.length > 0
                    ? html`
                        <div class="inline-pills">
                          ${this.analysis.forms.map(
                            (f) => html`
                              <a
                                class="mini-pill"
                                href=${f.has_local_file ? `/api/files/${f.doc_id}?download=1` : f.url}
                                target=${f.has_local_file ? "_self" : "_blank"}
                                rel="noreferrer"
                              >
                                ${iconDownload()}
                                <span>${f.title}</span>
                              </a>
                            `,
                          )}
                        </div>
                      `
                    : nothing}

                  ${this.analysis.key_clauses.length > 0
                    ? html`
                        <ol class="clause-list">
                          ${this.analysis.key_clauses.map(
                            (cl) => html`
                              <li>
                                <button
                                  type="button"
                                  class="clause-btn ${activeHighlight?.charStart === cl.char_start ? "active" : ""}"
                                  @click=${() =>
                                    this.jumpToHighlight(
                                      cl.label,
                                      cl.quote,
                                      cl.char_start,
                                      cl.char_end,
                                    )}
                                >
                                  <span class="clause-tag">${cl.label}</span>
                                  <span class="clause-quote">${cl.quote}</span>
                                </button>
                              </li>
                            `,
                          )}
                        </ol>
                      `
                    : nothing}

                  ${includeAskBox ? this.renderAskBox() : nothing}
                `
              : nothing}
          </div>
        </details>
      </div>
    `;
  }

  render() {
    const doc = this.doc;
    const canPreviewPdf = Boolean(
      doc && doc.file_preview_url && (doc.preview_mode === "pdf" || doc.doc_type === "pdf"),
    );
    const relations = dedupeRelations({
      selfId: doc?.doc_id,
      parent: doc?.parent_doc ?? null,
      attachments: [...(doc?.child_attachments || []), ...(doc?.sibling_attachments || [])],
      related: doc?.related_docs || [],
    });
    const relCount = (relations.parent ? 1 : 0) + relations.attachments.length + relations.related.length;

    const tabs: Array<{ id: "text" | "pdf" | "relations"; label: string }> = canPreviewPdf
      ? [
          { id: "pdf", label: doc?.doc_type === "pdf" ? "PDF 原件" : "原件预览" },
          { id: "text", label: "提取文本" },
        ]
      : [{ id: "text", label: "正文" }];
    if (relCount > 0) {
      tabs.push({ id: "relations", label: `附件与相关 (${relCount})` });
    }

    const effectiveTab: "text" | "pdf" | "relations" =
      this.activeTab === "pdf" && !canPreviewPdf
        ? "text"
        : this.activeTab === "relations" && relCount === 0
          ? "text"
          : this.activeTab;

    const selectedTabIdx = Math.max(0, tabs.findIndex((t) => t.id === effectiveTab));
    const activeHighlight = this.getEffectiveHighlight();
    const rawBody = doc?.content_text || "";

    return html`
      <aside class="outer" aria-label="文档阅读器与速读辅助">
        <div class="sheet">
          ${this.loading && !doc
            ? html`
                <div class="shimmer-box" aria-busy="true">
                  <div class="shimmer w80"></div>
                  <div class="shimmer w50"></div>
                  <div class="shimmer tall"></div>
                </div>
              `
            : !doc && this.error
              ? html`
                  <div class="doc-error-box">
                    <div class="doc-error-card" role="alert">
                      <div><strong>文档详情加载失败</strong></div>
                      <div>${formatUserError(this.error)}</div>
                      <div class="doc-error-actions">
                        <md-filled-tonal-button
                          @click=${() =>
                            this.dispatchEvent(new CustomEvent("retry-doc", { bubbles: true, composed: true }))}
                        >
                          重试
                        </md-filled-tonal-button>
                        <md-outlined-button
                          @click=${() =>
                            this.dispatchEvent(new CustomEvent("close-doc", { bubbles: true, composed: true }))}
                        >
                          关闭
                        </md-outlined-button>
                      </div>
                    </div>
                  </div>
                `
              : doc
              ? html`
                  <div class="header">
                    ${this.canGoBack
                      ? html`
                          <div class="back-row">
                            <md-text-button
                              @click=${() =>
                                this.dispatchEvent(new CustomEvent("go-back", { bubbles: true, composed: true }))}
                            >
                              <span class="btn-icon">${iconArrowBack()}</span>
                              <span>返回上一篇</span>
                            </md-text-button>
                          </div>
                        `
                      : nothing}

                    <div class="title-row">
                      <h2>${doc.title}</h2>
                      <div class="win-actions">
                        <md-text-button
                          class="desktop-only"
                          @click=${() =>
                            this.dispatchEvent(
                              new CustomEvent("toggle-focus", { bubbles: true, composed: true }),
                            )}
                        >
                          <span class="btn-icon">${iconFullScreen(this.focusMode)}</span>
                          <span>${this.focusMode ? "分栏" : "全宽"}</span>
                        </md-text-button>
                        <md-text-button
                          @click=${() =>
                            this.dispatchEvent(new CustomEvent("close-doc", { bubbles: true, composed: true }))}
                        >
                          <span class="btn-icon">${iconClose()}</span>
                          <span class="desktop-only">关闭</span>
                          <span class="mobile-only">返回列表</span>
                        </md-text-button>
                      </div>
                    </div>

                    <p class="meta-line">
                      <span>
                        ${doc.site_name}${doc.section && doc.section !== doc.site_name ? ` › ${doc.section}` : ""}
                      </span>
                      <span>${formatDocType(doc.doc_type)}</span>
                      ${doc.doc_type === "html" && doc.doc_kind === "general"
                        ? nothing
                        : html`<span>${DOC_KIND_LABELS[doc.doc_kind] || doc.doc_kind}</span>`}
                      <span>${doc.published_at ? `发布于 ${doc.published_at}` : "日期未注明"}</span>
                      ${doc.file_size > 0 ? html`<span>${formatBytes(doc.file_size)}</span>` : nothing}
                    </p>
                    ${doc.access_note ? html`<p class="access-note">${doc.access_note}</p>` : nothing}

                    <div class="nav-bar">
                      <md-tabs
                        aria-label="阅读器视图切换"
                        .activeTabIndex=${selectedTabIdx}
                        @change=${(e: Event) => {
                          const idx = (e.currentTarget as MdTabs).activeTabIndex;
                          if (idx < 0 || idx >= tabs.length) return;
                          const next = tabs[idx].id;
                          if (next !== effectiveTab) this.emitTabChange(next);
                        }}
                      >
                        ${tabs.map((t) => html`<md-primary-tab>${t.label}</md-primary-tab>`)}
                      </md-tabs>

                      <div class="doc-links">
                        ${doc.file_download_url
                          ? html`
                              <md-filled-tonal-button href=${doc.file_download_url}>
                                <span class="btn-icon">${iconDownload()}</span>
                                <span>下载原件</span>
                              </md-filled-tonal-button>
                            `
                          : nothing}
                        <md-outlined-button href=${doc.url} target="_blank" rel="noreferrer">
                          <span class="btn-icon">${iconOpenInNew()}</span>
                          <span>查看官网</span>
                        </md-outlined-button>
                      </div>
                    </div>
                  </div>

                  <div class="body-scroll ${effectiveTab === "pdf" && canPreviewPdf ? "pdf-mode" : ""}">
                    ${doc.newer_version
                      ? html`
                          <div class="banner-note primary">
                            <span>
                              存在更新版本：<strong>${doc.newer_version.title}</strong>
                              （${doc.newer_version.published_at || doc.newer_version.doc_year}）
                            </span>
                            <button
                              type="button"
                              class="link-btn"
                              @click=${() => this.emitOpenDocId(doc.newer_version!.doc_id, "text")}
                            >
                              查看新版
                            </button>
                          </div>
                        `
                      : nothing}

                    ${canPreviewPdf
                      ? html`
                          <div class="pdf-slot ${effectiveTab === "pdf" ? "" : "is-hidden"}">
                            ${effectiveTab === "pdf"
                              ? html`<div class="pdf-assist">${this.renderSpeedCard(canPreviewPdf, activeHighlight, true)}</div>`
                              : nothing}
                            <ustc-pdf-viewer
                              src=${doc.file_preview_url || ""}
                              ?active=${effectiveTab === "pdf"}
                            ></ustc-pdf-viewer>
                          </div>
                        `
                      : nothing}
                    ${effectiveTab === "pdf" && canPreviewPdf
                      ? nothing
                      : effectiveTab === "relations"
                        ? html`
                            <div class="relations-list">
                              ${relations.parent
                                ? html`
                                    <div class="rel-card">
                                      <div>
                                        <div class="meta-line">所属通知页面</div>
                                        <button
                                          type="button"
                                          class="link-btn"
                                          @click=${() => this.emitOpenDocId(relations.parent!.doc_id, "text")}
                                        >
                                          ${relations.parent!.title}
                                        </button>
                                      </div>
                                    </div>
                                  `
                                : nothing}
                              ${relations.attachments.map(
                                (att) => html`
                                  <div class="rel-card">
                                    <div>
                                      <button
                                        type="button"
                                        class="link-btn"
                                        @click=${() =>
                                          this.emitOpenDocId(
                                            att.doc_id,
                                            att.has_local_file &&
                                              ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx"].includes(att.doc_type)
                                              ? "pdf"
                                              : "text",
                                          )}
                                      >
                                        ${att.title}
                                      </button>
                                      <div class="meta-line">
                                        <span>${formatDocType(att.doc_type)}</span>
                                        <span>${att.published_at || "日期未注明"}</span>
                                      </div>
                                    </div>
                                    ${att.has_local_file
                                      ? html`
                                          <md-outlined-button href=${`/api/files/${att.doc_id}?download=1`}>
                                            下载
                                          </md-outlined-button>
                                        `
                                      : nothing}
                                  </div>
                                `,
                              )}
                              ${relations.related.map(
                                (rel) => html`
                                  <div class="rel-card">
                                    <div>
                                      <div class="meta-line">
                                        ${rel.is_newer ? "新版通知" : "相关文档"}${rel.site_name ? ` · ${rel.site_name}` : ""}
                                      </div>
                                      <button
                                        type="button"
                                        class="link-btn"
                                        @click=${() => this.emitOpenDocId(rel.doc_id, "text")}
                                      >
                                        ${rel.title}
                                      </button>
                                    </div>
                                  </div>
                                `,
                              )}
                            </div>
                          `
                        : html`
                            ${this.renderSpeedCard(canPreviewPdf, activeHighlight, true)}

                            ${activeHighlight
                              ? html`
                                  <div class="banner-note primary" role="status">
                                    <span>已定位原文段落：<strong>${activeHighlight.label}</strong></span>
                                    <span class="banner-actions">
                                      ${canPreviewPdf
                                        ? html`
                                            <button
                                              type="button"
                                              class="link-btn"
                                              @click=${() => this.emitTabChange("pdf")}
                                            >
                                              回原件
                                            </button>
                                          `
                                        : nothing}
                                      <button type="button" class="link-btn" @click=${() => this.clearActiveAnchor(true)}>
                                        清除定位
                                      </button>
                                    </span>
                                  </div>
                                `
                              : nothing}

                            ${!rawBody.trim()
                              ? html`
                                  <div class="banner-note">
                                    <span>当前文件暂无可展示正文内容，请下载原件或访问官网查看。</span>
                                  </div>
                                `
                              : activeHighlight || this.showRawText
                                ? this.renderExactBody(rawBody, activeHighlight)
                                : this.renderNormalizedBody(rawBody, doc.title, doc.doc_type)}
                          `}
                  </div>

                  <div class="footer-bar">
                    <div class="footer-meta">
                      <span>收录于 ${doc.collected_at ? doc.collected_at.slice(0, 10) : "近期"}</span>
                    </div>
                    <div class="footer-tools">
                      ${rawBody.trim() && effectiveTab === "text" && !activeHighlight && this.hitCount > 0
                        ? html`
                            <div class="hit-nav" role="group" aria-label="命中位置">
                              <span>第 ${this.activeHitIdx + 1} / ${this.hitCount} 处命中</span>
                              <button
                                type="button"
                                class="hit-btn"
                                title="上一处命中（快捷键 Shift+N）"
                                @click=${() => this.stepHit(-1)}
                              >
                                上一处
                              </button>
                              <button
                                type="button"
                                class="hit-btn"
                                title="下一处命中（快捷键 n）"
                                @click=${() => this.stepHit(1)}
                              >
                                下一处
                              </button>
                            </div>
                          `
                        : nothing}
                      ${rawBody.trim() && effectiveTab === "text"
                        ? html`
                            <button
                              type="button"
                              class="link-btn"
                              @click=${() => {
                                this.clearActiveAnchor(false);
                                this.showRawText = !this.showRawText;
                              }}
                            >
                              ${this.showRawText ? "切换排版视图" : "查看原始文本"}
                            </button>
                          `
                        : nothing}
                    </div>
                  </div>
                `
              : nothing}
        </div>
      </aside>
    `;
  }
}
