import { LitElement, css, html, nothing } from "lit";
import { customElement, query, state } from "lit/decorators.js";
import "@material/web/button/text-button.js";
import "@material/web/chips/assist-chip.js";
import "@material/web/chips/chip-set.js";
import {
  APP_NAME,
  FEED_TOPIC_OPTIONS,
  getDocument,
  getFeed,
  getHealth,
  getSources,
  getStats,
  searchDocs,
  synthesizeDocs,
} from "./api";
import {
  RESULT_PAGE_SIZE,
  buildActiveFilterChips,
  formatSnapshotDate,
  matchCampusSystems,
  nextResultLimit,
  readViewLocation,
  writeViewLocation,
  type ActiveFilterChip,
  type ViewLocation,
} from "./lib/view-model";
import { iconApps, iconOpenInNew } from "./lib/icons";
import "./components/ustc-doc-inspector";
import "./components/ustc-overview-card";
import "./components/ustc-result-list";
import "./components/ustc-search-box";
import type { UstcSearchBox } from "./components/ustc-search-box";
import "./components/ustc-sources-dialog";
import "./components/ustc-topic-bar";
import type {
  BackendMode,
  CorpusStats,
  DocumentItem,
  FeedResponse,
  FeedTopic,
  HealthStatus,
  SearchFilters,
  SearchResponse,
  SourceItem,
  SynthesisCitation,
  SynthesisResponse,
} from "./types";

const RECENT_STORAGE_KEY = "ustc-search:recent:v1";
const HERO_TOPIC_KEYS = new Set<FeedTopic>(["deadlines", "forms", "policy", "all"]);

const DEFAULT_FILTERS: SearchFilters = {
  site_id: "",
  dept_type: "",
  doc_type: "",
  doc_kind: "",
  year: "",
  opportunity_only: false,
  attachments_only: false,
  sort_by: "relevance",
  backend: "auto",
};

interface DocHistoryEntry {
  docId: string;
  title: string;
  tab: "text" | "pdf" | "relations";
}

interface RunOptions {
  history?: "push" | "replace" | "skip";
  preserveView?: boolean;
  limit?: number;
}

function loadRecentQueries(): string[] {
  try {
    const raw = window.localStorage.getItem(RECENT_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed.filter((x): x is string => typeof x === "string" && x.trim().length > 0).slice(0, 5);
  } catch {
    return [];
  }
}

function saveRecentQueries(items: string[]): void {
  try {
    window.localStorage.setItem(RECENT_STORAGE_KEY, JSON.stringify(items));
  } catch {
    // ignore storage errors
  }
}

@customElement("ustc-app")
export class UstcApp extends LitElement {
  static styles = css`
    *,
    *::before,
    *::after {
      box-sizing: border-box;
    }
    :host {
      display: block;
      min-height: 100dvh;
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-on-surface);
    }
    .sr-only {
      position: absolute;
      top: 0;
      left: 0;
      width: 1px;
      height: 1px;
      overflow: hidden;
      clip: rect(0 0 0 0);
      white-space: nowrap;
    }
    .hero-shell {
      min-height: 100dvh;
      display: flex;
      flex-direction: column;
    }
    .hero-top {
      display: flex;
      align-items: center;
      justify-content: flex-end;
      padding: 12px 20px;
    }
    .hero-main {
      flex: 1;
      width: 100%;
      max-width: 680px;
      margin: 0 auto;
      padding: 16px 20px 28px;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 22px;
    }
    .brand-hero {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 12px;
    }
    .brand-hero img {
      height: 38px;
      width: 38px;
      object-fit: contain;
    }
    .brand-hero h1 {
      margin: 0;
      font-size: var(--md-sys-typescale-headline-small-size);
      font-weight: 600;
      letter-spacing: 0;
      line-height: 1.25;
      color: var(--md-sys-color-on-surface);
    }
    .chips-section {
      width: 100%;
      display: grid;
      gap: 12px;
      justify-items: center;
    }
    md-chip-set {
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      --md-assist-chip-container-height: 32px;
      --md-assist-chip-label-text-size: var(--md-sys-typescale-body-medium-size);
      --md-assist-chip-outline-color: var(--md-sys-color-outline-variant);
    }
    .recent-row {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: center;
      gap: 6px;
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
    }
    .recent-btn,
    .recent-clear {
      min-height: 28px;
      padding: 0 10px;
      border-radius: var(--md-sys-shape-corner-full);
      border: none;
      font-size: var(--md-sys-typescale-label-medium-size);
      cursor: pointer;
      transition: background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    @media (pointer: coarse) {
      .recent-btn,
      .recent-clear {
        min-height: 36px;
      }
    }
    .recent-btn {
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-primary);
      font-weight: 500;
    }
    .recent-btn:hover {
      background: var(--md-sys-color-surface-container);
    }
    .recent-clear {
      background: transparent;
      color: var(--md-sys-color-on-surface-variant);
    }
    .recent-clear:hover {
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-on-surface);
    }
    .recent-btn:focus-visible,
    .recent-clear:focus-visible,
    .logo-home:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
    }
    .hero-footer {
      padding: 16px;
      text-align: center;
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
      font-variant-numeric: tabular-nums;
    }
    .footer-trigger {
      border: none;
      background: none;
      padding: 4px 8px;
      border-radius: var(--md-sys-shape-corner-small);
      color: inherit;
      font-size: inherit;
      font-variant-numeric: tabular-nums;
      cursor: pointer;
    }
    .footer-trigger:hover {
      color: var(--md-sys-color-primary);
      text-decoration: underline;
    }
    .footer-trigger:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
    }
    .system-onebox {
      border-radius: var(--md-sys-shape-corner-large);
      background: var(--md-sys-color-surface-container-low);
      padding: 12px 14px;
      display: grid;
      gap: 8px;
    }
    .onebox-label {
      font-size: var(--md-sys-typescale-body-small-size);
      font-weight: 600;
      color: var(--md-sys-color-on-surface-variant);
    }
    .onebox-links {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }
    .onebox-card {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      min-height: 36px;
      padding: 6px 12px;
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-primary);
      text-decoration: none;
      font-size: var(--md-sys-typescale-body-medium-size);
      font-weight: 500;
      transition: background-color var(--md-sys-motion-duration-short2) var(--md-sys-motion-easing-standard);
    }
    .onebox-card:hover {
      background: var(--md-sys-color-surface-container-high);
    }
    .onebox-card:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
    }
    .onebox-detail {
      font-size: var(--md-sys-typescale-body-small-size);
      font-weight: 400;
      color: var(--md-sys-color-on-surface-variant);
    }
    .shared-note {
      border-radius: var(--md-sys-shape-corner-large);
      background: var(--md-sys-color-surface-container-low);
      padding: 16px;
      font-size: var(--md-sys-typescale-body-medium-size);
      color: var(--md-sys-color-on-surface-variant);
    }
    .workspace-shell {
      height: 100dvh;
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }
    header.topbar {
      flex-shrink: 0;
      position: relative;
      z-index: 20;
      background: var(--md-sys-color-surface);
    }
    .topbar-inner {
      max-width: 1280px;
      margin: 0 auto;
      padding: 10px 16px;
      display: flex;
      align-items: center;
      gap: 14px;
    }
    @media (min-width: 900px) {
      .topbar-inner {
        margin: 0 0 0 max(0px, calc((100vw - 1280px) / 2));
        width: min(100%, 1280px);
        padding: 10px 20px;
        display: grid;
        grid-template-columns: 124px minmax(0, 680px) minmax(0, 1fr);
        align-items: center;
        gap: 16px;
      }
      .topbar-search {
        max-width: none;
      }
      .topbar-right {
        justify-self: end;
        margin-left: 0;
      }
    }
    .logo-home {
      display: inline-flex;
      align-items: center;
      gap: 8px;
      background: none;
      border: none;
      padding: 4px 6px;
      border-radius: var(--md-sys-shape-corner-small);
      cursor: pointer;
      color: var(--md-sys-color-on-surface);
      font-size: var(--md-sys-typescale-body-medium-size);
      font-weight: 600;
      flex-shrink: 0;
      transition: background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    .logo-home:hover {
      background: var(--md-sys-color-surface-container-low);
    }
    .logo-home img {
      height: 26px;
      width: auto;
    }
    .logo-text {
      white-space: nowrap;
    }
    .topbar-search {
      flex: 1;
      max-width: 640px;
      min-width: 0;
    }
    .topbar-right {
      margin-left: auto;
      flex-shrink: 0;
      display: flex;
      align-items: center;
      gap: 8px;
    }
    @media (min-width: 1024px) {
      .workspace-shell.has-split .topbar-inner {
        margin: 0;
        width: 100%;
        max-width: none;
        padding: 10px 20px;
      }
    }
    @media (max-width: 720px) {
      .logo-text,
      .topbar-right .sources-label {
        display: none;
      }
      .topbar-inner {
        gap: 8px;
        padding: 8px 12px;
      }
    }
    main.workspace-body {
      flex: 1;
      min-height: 0;
      overflow: hidden;
      display: block;
    }
    main.workspace-body.split {
      display: grid;
      grid-template-columns: minmax(0, 52%) minmax(0, 48%);
    }
    .results-scroll {
      height: 100%;
      overflow-y: auto;
      overflow-x: clip;
      padding: 18px 20px 36px;
    }
    .results-track {
      width: 100%;
    }
    .results-column {
      max-width: 720px;
      width: 100%;
      margin: 0 auto;
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 16px;
    }
    @media (min-width: 900px) {
      main.workspace-body:not(.split) .results-scroll {
        padding: 18px 0 36px;
      }
      main.workspace-body:not(.split) .results-track {
        max-width: 1280px;
        margin: 0 0 0 max(0px, calc((100vw - 1280px) / 2));
        width: min(100%, 1280px);
        padding-left: 160px;
        padding-right: 20px;
      }
      main.workspace-body:not(.split) .results-column {
        margin: 0;
      }
    }
    .inspector-slot {
      height: 100%;
      min-height: 0;
    }
    @media (max-width: 1023px) {
      main.workspace-body.split {
        display: block;
      }
      .results-scroll {
        padding: 14px 12px 28px;
      }
      .results-scroll.mobile-hidden {
        display: none;
      }
      .workspace-shell.has-inspector header.topbar {
        display: none;
      }
    }
    .topic-pills {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
    }
    .topic-pill {
      display: inline-flex;
      align-items: center;
      min-height: 32px;
      padding: 0 12px;
      border: 1px solid var(--md-sys-color-outline-variant);
      border-radius: var(--md-sys-shape-corner-full);
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-on-surface-variant);
      font-size: var(--md-sys-typescale-label-large-size);
      font-weight: 500;
      cursor: pointer;
      transition:
        background-color var(--md-sys-motion-duration-short2) var(--md-sys-motion-easing-standard),
        border-color var(--md-sys-motion-duration-short2) var(--md-sys-motion-easing-standard),
        color var(--md-sys-motion-duration-short2) var(--md-sys-motion-easing-standard);
    }
    .topic-pill:hover {
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-on-surface);
    }
    .topic-pill[aria-pressed="true"] {
      background: var(--md-sys-color-primary-container);
      border-color: transparent;
      color: var(--md-sys-color-on-primary-container);
    }
    .topic-pill:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
    }
    .btn-icon {
      display: inline-flex;
      margin-right: 4px;
      vertical-align: middle;
    }
  `;

  @state() private queryInput = "";
  @state() private activeQuery = "";
  @state() private activeTopic: FeedTopic | null = null;
  @state() private filters: SearchFilters = { ...DEFAULT_FILTERS };
  @state() private focusMode = false;

  @state() private health: HealthStatus | null = null;
  @state() private stats: CorpusStats | null = null;
  @state() private sources: SourceItem[] = [];
  @state() private sourcesOpen = false;
  @state() private dialogInitialTab: "systems" | "sources" | "advanced" = "systems";
  @state() private debugMode = false;
  @state() private recentQueries: string[] = loadRecentQueries();

  @state() private searchData: SearchResponse | null = null;
  @state() private feedData: FeedResponse | null = null;
  @state() private searching = false;
  @state() private searchError: string | null = null;

  @state() private selectedDoc: DocumentItem | null = null;
  @state() private docLoading = false;
  @state() private docError: string | null = null;
  @state() private inspectorTab: "text" | "pdf" | "relations" = "text";
  @state() private docHistory: DocHistoryEntry[] = [];

  @state() private selectMode = false;
  @state() private checkedIds: string[] = [];
  @state() private synthData: SynthesisResponse | null = null;
  @state() private synthLoading = false;
  @state() private synthError: string | null = null;
  @state() private overviewDismissed = false;
  @state() private activeCitation: SynthesisCitation | null = null;
  @state() private pendingNavDocId: string | null = null;
  @state() private liveStatus = "";
  @state() private resultLimit = RESULT_PAGE_SIZE;
  @state() private loadingMore = false;
  @state() private loadMoreError: string | null = null;

  @query("ustc-search-box") private searchBoxEl?: UstcSearchBox;

  private suspendHistory = false;
  private historyMode: "push" | "replace" | "skip" = "replace";
  private lastDialogTrigger: HTMLElement | null = null;

  private openSourcesDialog(tab: "systems" | "sources" | "advanced" = "systems", e?: Event, enableDebug = false): void {
    const active = this.renderRoot instanceof ShadowRoot ? this.renderRoot.activeElement : document.activeElement;
    const target = (e?.currentTarget as HTMLElement | null) || (active as HTMLElement | null);
    this.lastDialogTrigger = target;
    if (enableDebug) this.debugMode = true;
    this.dialogInitialTab = tab;
    this.sourcesOpen = true;
  }

  private searchAbort?: AbortController;
  private synthAbort?: AbortController;
  private docAbort?: AbortController;
  private keyboardNavTimer: number | null = null;
  private lastDocRequest: {
    id: string;
    tab: "text" | "pdf" | "relations";
    citation: SynthesisCitation | null;
    pushHistory: boolean;
  } | null = null;

  connectedCallback(): void {
    this.suspendHistory = true;
    super.connectedCallback();
    window.addEventListener("keydown", this.onGlobalKeydown);
    window.addEventListener("keyup", this.onGlobalKeyup);
    window.addEventListener("popstate", this.onPopState);
    void this.bootstrap();
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    window.removeEventListener("keydown", this.onGlobalKeydown);
    window.removeEventListener("keyup", this.onGlobalKeyup);
    window.removeEventListener("popstate", this.onPopState);
    this.searchAbort?.abort();
    this.synthAbort?.abort();
    this.docAbort?.abort();
    this.clearKeyboardNavTimer();
  }

  private clearKeyboardNavTimer(): void {
    if (this.keyboardNavTimer !== null) {
      window.clearTimeout(this.keyboardNavTimer);
      this.keyboardNavTimer = null;
    }
    this.pendingNavDocId = null;
  }

  updated(): void {
    if (this.selectedDoc) {
      document.title = `${this.selectedDoc.title} · ${APP_NAME}`;
    } else if (this.activeQuery && !this.activeTopic) {
      document.title = `${this.activeQuery} · 搜索结果 · ${APP_NAME}`;
    } else if (this.activeTopic) {
      document.title = `${this.feedData?.topic_label || "专题浏览"} · ${APP_NAME}`;
    } else {
      document.title = APP_NAME;
    }
    if (!this.suspendHistory && this.historyMode !== "skip") {
      this.writeHistory(this.historyMode === "push" ? "push" : "replace");
    }
    this.historyMode = "replace";
  }

  private markHistory(mode: "push" | "replace" | "skip"): void {
    this.historyMode = mode;
  }

  private currentLocation(): ViewLocation {
    return {
      q: this.activeQuery,
      topic: this.activeTopic,
      site: this.filters.site_id,
      deptType: this.filters.dept_type,
      docKind: this.filters.doc_kind,
      year: this.filters.year,
      doc: this.selectedDoc?.doc_id || "",
    };
  }

  private writeHistory(mode: "push" | "replace"): void {
    if (this.suspendHistory) return;
    const next = writeViewLocation(this.currentLocation());
    if (next === window.location.search) return;
    const url = `${window.location.pathname}${next}${window.location.hash}`;
    if (mode === "push") window.history.pushState({ ustc: true }, "", url);
    else window.history.replaceState({ ustc: true }, "", url);
  }

  private async bootstrap(): Promise<void> {
    const rawParams = new URLSearchParams(window.location.search);
    if (rawParams.get("debug") === "1") this.debugMode = true;
    const initial = readViewLocation(window.location.search);
    const metadata = this.refreshMetadata(this.filters.backend);
    if (initial.q || initial.topic || initial.doc || initial.site || initial.deptType || initial.docKind || initial.year) {
      await this.restoreLocation(initial);
    }
    this.suspendHistory = false;
    this.historyMode = "replace";
    await metadata;
  }

  private onPopState = (): void => {
    void this.restoreLocation(readViewLocation(window.location.search));
  };

  private async restoreLocation(loc: ViewLocation): Promise<void> {
    const canonical =
      !loc.q && !loc.topic && (loc.doc || loc.site || loc.deptType || loc.docKind || loc.year)
        ? { ...loc, topic: "all" as const }
        : loc;
    const current = this.currentLocation();
    const sameList =
      Boolean(canonical.q || canonical.topic) &&
      current.q === canonical.q &&
      current.topic === canonical.topic &&
      current.site === canonical.site &&
      current.deptType === canonical.deptType &&
      current.docKind === canonical.docKind &&
      current.year === canonical.year &&
      Boolean(this.searchData || this.feedData);
    this.suspendHistory = true;
    try {
      if (sameList) {
        if (canonical.doc && canonical.doc !== this.selectedDoc?.doc_id) {
          await this.openDocumentById(canonical.doc, "pdf", null, false, { history: "skip" });
        } else if (!canonical.doc && this.selectedDoc) {
          this.selectedDoc = null;
          this.docError = null;
          this.docHistory = [];
          this.focusMode = false;
        }
        return;
      }
      this.resultLimit = RESULT_PAGE_SIZE;
      this.filters = {
        ...DEFAULT_FILTERS,
        backend: this.filters.backend,
        site_id: canonical.site,
        dept_type: canonical.deptType,
        doc_kind: canonical.docKind,
        year: canonical.year,
        sort_by: canonical.topic ? "newest" : "relevance",
      };
      this.queryInput = canonical.q;
      this.activeQuery = canonical.q;
      if (!canonical.q && !canonical.topic) {
        this.resetWorkspace();
      } else if (canonical.topic) {
        await this.executeFeed(canonical.topic, this.filters, "extractive", true, { history: "skip" });
      } else {
        await this.executeSearch(canonical.q, this.filters, { history: "skip" });
      }
      if (canonical.doc) {
        await this.openDocumentById(canonical.doc, "pdf", null, false, { history: "skip" });
      } else if (!sameList) {
        this.selectedDoc = null;
        this.docError = null;
        this.docHistory = [];
        this.focusMode = false;
      }
    } finally {
      this.suspendHistory = false;
      this.historyMode = "replace";
      if (writeViewLocation(this.currentLocation()) !== window.location.search) {
        this.writeHistory("replace");
      }
    }
  }

  private async refreshMetadata(backend: BackendMode): Promise<void> {
    try {
      const [h, st, src] = await Promise.all([
        getHealth(),
        getStats(backend),
        getSources(backend),
      ]);
      this.health = h;
      this.stats = st;
      this.sources = src.sources;
    } catch {
      // ignore transient metadata load failures
    }
  }

  private recordRecentQuery(q: string): void {
    const next = [q, ...this.recentQueries.filter((x) => x !== q)].slice(0, 5);
    this.recentQueries = next;
    saveRecentQueries(next);
  }

  private async executeFeed(
    topic: FeedTopic,
    nextFilters: SearchFilters,
    synthesisMode: "extractive" | "llm" = "extractive",
    preserveQuery = false,
    options?: RunOptions,
  ): Promise<void> {
    const preserveView = Boolean(options?.preserveView);
    const shouldSynthesize = !preserveView && !this.overviewDismissed;
    this.clearKeyboardNavTimer();
    this.searchAbort?.abort();
    if (!preserveView) this.synthAbort?.abort();
    const ctrl = new AbortController();
    this.searchAbort = ctrl;
    this.markHistory(options?.history ?? (preserveView ? "skip" : "push"));
    if (preserveView && options?.limit) this.resultLimit = options.limit;
    else if (!preserveView) this.resultLimit = RESULT_PAGE_SIZE;

    this.activeTopic = topic;
    if (!preserveQuery && !preserveView) {
      this.activeQuery = "";
      this.queryInput = "";
      this.searchData = null;
    }
    if (preserveView) this.loadingMore = true;
    else this.searching = true;
    if (shouldSynthesize) this.synthLoading = true;
    else if (!preserveView) {
      this.synthLoading = false;
      this.synthData = null;
    }
    this.searchError = null;
    if (!preserveView) this.synthError = null;
    this.loadMoreError = null;
    if (!preserveView) {
      this.focusMode = false;
      this.activeCitation = null;
      this.selectMode = false;
      this.checkedIds = [];
      this.docHistory = [];
    }
    this.liveStatus = preserveView ? "正在加载更多文档" : "正在整理专题结论与列表";

    try {
      const res = await getFeed(topic, nextFilters, {
        limit: this.resultLimit,
        synthesisMode,
        includeSynthesis: shouldSynthesize,
        signal: ctrl.signal,
      });
      if (ctrl.signal.aborted) return;
      this.feedData = res;
      if (shouldSynthesize) this.synthData = res.synthesis;
      if (!preserveView && this.selectedDoc && !res.hits.some((h) => h.doc_id === this.selectedDoc?.doc_id)) {
        this.selectedDoc = null;
      }
      this.liveStatus = `${res.topic_label}共约 ${res.total_candidates} 份文档`;
    } catch (err) {
      if (ctrl.signal.aborted) return;
      const msg = err instanceof Error ? err.message : "专题加载失败";
      if (preserveView) this.loadMoreError = msg;
      else {
        this.searchError = msg;
        this.synthError = msg;
      }
      this.liveStatus = `专题加载失败：${msg}`;
    } finally {
      if (this.searchAbort === ctrl) {
        this.searching = false;
        this.loadingMore = false;
        if (!preserveView) this.synthLoading = false;
      }
    }
  }

  private async executeSearch(q: string, nextFilters: SearchFilters, options?: RunOptions): Promise<void> {
    const trimmed = q.trim();
    if (!trimmed) return;
    const preserveView = Boolean(options?.preserveView);
    if (!preserveView && trimmed !== this.activeQuery) {
      this.overviewDismissed = false;
    }
    const shouldSynthesize = !preserveView && !this.overviewDismissed;
    this.clearKeyboardNavTimer();
    this.searchAbort?.abort();
    if (!preserveView) this.synthAbort?.abort();
    const sCtrl = new AbortController();
    const syCtrl = new AbortController();
    this.searchAbort = sCtrl;
    if (shouldSynthesize) this.synthAbort = syCtrl;
    this.markHistory(options?.history ?? (preserveView ? "skip" : "push"));
    if (preserveView && options?.limit) this.resultLimit = options.limit;
    else if (!preserveView) this.resultLimit = RESULT_PAGE_SIZE;

    if (!preserveView && options?.history !== "skip") this.recordRecentQuery(trimmed);
    if (!preserveView) {
      this.activeTopic = null;
      this.feedData = null;
      this.focusMode = false;
      this.synthData = null;
      this.activeCitation = null;
      this.selectMode = false;
      this.checkedIds = [];
      this.docHistory = [];
    }
    this.activeQuery = trimmed;
    this.queryInput = trimmed;
    if (preserveView) this.loadingMore = true;
    else this.searching = true;
    if (shouldSynthesize) this.synthLoading = true;
    else if (!preserveView) this.synthLoading = false;
    this.searchError = null;
    if (!preserveView) this.synthError = null;
    this.loadMoreError = null;
    this.liveStatus = preserveView ? "正在加载更多结果" : `正在检索“${trimmed}”并生成结论`;

    const sTask = (async () => {
      try {
        const res = await searchDocs(trimmed, nextFilters, this.resultLimit, sCtrl.signal);
        if (sCtrl.signal.aborted) return;
        this.searchData = res;
        if (!preserveView && this.selectedDoc && !res.hits.some((h) => h.doc_id === this.selectedDoc?.doc_id)) {
          this.selectedDoc = null;
        }
        this.liveStatus = `找到约 ${res.total_candidates} 份关于“${trimmed}”的文档`;
      } catch (err) {
        if (sCtrl.signal.aborted) return;
        const msg = err instanceof Error ? err.message : "搜索失败";
        if (preserveView) this.loadMoreError = msg;
        else this.searchError = msg;
      } finally {
        if (this.searchAbort === sCtrl) {
          this.searching = false;
          this.loadingMore = false;
        }
      }
    })();

    const syTask = !shouldSynthesize
      ? Promise.resolve()
      : (async () => {
      try {
        const res = await synthesizeDocs(
          { query: trimmed, mode: "extractive", filters: nextFilters, top_k: 6 },
          syCtrl.signal,
        );
        if (syCtrl.signal.aborted) return;
        this.synthData = res;
      } catch (err) {
        if (syCtrl.signal.aborted) return;
        this.synthError = err instanceof Error ? err.message : "要点整理失败";
      } finally {
        if (this.synthAbort === syCtrl) this.synthLoading = false;
      }
    })();

    await Promise.allSettled([sTask, syTask]);
  }

  private async triggerManualSynthesis(
    mode: "extractive" | "llm",
    explicitIds?: string[],
  ): Promise<void> {
    this.overviewDismissed = false;
    if (this.activeTopic) {
      await this.executeFeed(this.activeTopic, this.filters, mode);
      return;
    }
    const q = (this.activeQuery || this.queryInput).trim();
    if (!q) return;
    this.synthAbort?.abort();
    const ctrl = new AbortController();
    this.synthAbort = ctrl;
    this.synthLoading = true;
    this.synthError = null;
    try {
      const res = await synthesizeDocs(
        { query: q, mode, doc_ids: explicitIds, filters: this.filters, top_k: 6 },
        ctrl.signal,
      );
      if (ctrl.signal.aborted) return;
      this.synthData = res;
    } catch (err) {
      if (ctrl.signal.aborted) return;
      this.synthError = err instanceof Error ? err.message : "要点整理失败";
    } finally {
      if (this.synthAbort === ctrl) this.synthLoading = false;
    }
  }

  private async openDocumentById(
    docIdOrKey: string,
    preferredTab: "text" | "pdf" | "relations" = "text",
    citationToFocus: SynthesisCitation | null = null,
    pushHistory = false,
    options?: RunOptions,
  ): Promise<void> {
    this.clearKeyboardNavTimer();
    this.docAbort?.abort();
    const ctrl = new AbortController();
    this.docAbort = ctrl;

    if (pushHistory && this.selectedDoc && this.selectedDoc.doc_id !== docIdOrKey) {
      this.docHistory = [
        ...this.docHistory,
        { docId: this.selectedDoc.doc_id, title: this.selectedDoc.title, tab: this.inspectorTab },
      ].slice(-15);
    } else if (!pushHistory) {
      this.docHistory = [];
    }

    this.docLoading = true;
    this.docError = null;
    this.lastDocRequest = { id: docIdOrKey, tab: preferredTab, citation: citationToFocus, pushHistory };
    this.activeCitation = citationToFocus;
    this.inspectorTab = preferredTab;

    try {
      const fullDoc = await getDocument(docIdOrKey, this.filters.backend, ctrl.signal);
      if (ctrl.signal.aborted) return;
      this.markHistory(options?.history ?? "push");
      this.selectedDoc = fullDoc;
      const canPreviewPdf = Boolean(
        fullDoc.file_preview_url && (fullDoc.preview_mode === "pdf" || fullDoc.doc_type === "pdf"),
      );
      if (preferredTab === "pdf" && !canPreviewPdf) {
        this.inspectorTab = "text";
      } else if (
        preferredTab === "text" &&
        !citationToFocus &&
        fullDoc.doc_type === "pdf" &&
        fullDoc.parse_status === "unreadable_scan" &&
        canPreviewPdf
      ) {
        this.inspectorTab = "pdf";
      }
    } catch (err) {
      if (ctrl.signal.aborted) return;
      const msg = err instanceof Error ? err.message : "文档详情加载失败";
      this.docError = msg;
      this.selectedDoc = null;
      this.liveStatus = `文档详情加载失败：${msg}`;
    } finally {
      if (this.docAbort === ctrl) this.docLoading = false;
    }
  }

  private async goBackDoc(): Promise<void> {
    if (this.docHistory.length === 0) return;
    const prev = this.docHistory[this.docHistory.length - 1];
    this.docHistory = this.docHistory.slice(0, -1);
    await this.openDocumentById(prev.docId, prev.tab, null, false);
  }

  private handleUpdateFilter<K extends keyof SearchFilters>(key: K, value: SearchFilters[K]): void {
    const next = { ...this.filters, [key]: value };
    if (key === "site_id" && typeof value === "string" && value && next.dept_type) {
      const matched = this.sources.find((s) => s.site_id === value);
      if (matched && matched.dept_type && matched.dept_type !== next.dept_type) {
        next.dept_type = "";
      }
    }
    this.filters = next;
    if (key === "backend") {
      void this.refreshMetadata(value as BackendMode);
    }
    if (this.activeTopic) {
      void this.executeFeed(this.activeTopic, next, "extractive", Boolean(this.activeQuery));
    } else if (this.activeQuery) {
      void this.executeSearch(this.activeQuery, next);
    }
  }

  private handleSelectDeptType(deptType: string): void {
    const next = { ...this.filters, dept_type: deptType };
    if (deptType && next.site_id) {
      const matched = this.sources.find((s) => s.site_id === next.site_id);
      if (!matched || matched.dept_type !== deptType) {
        next.site_id = "";
      }
    }
    this.filters = next;
    if (this.activeTopic) {
      void this.executeFeed(this.activeTopic, next, "extractive", Boolean(this.activeQuery));
    } else if (this.activeQuery) {
      void this.executeSearch(this.activeQuery, next);
    }
  }

  private handleRemoveFilter(key: ActiveFilterChip["key"]): void {
    if (key === "sort_by") {
      this.handleUpdateFilter("sort_by", this.activeTopic ? "newest" : "relevance");
    } else if (key === "attachments_only" || key === "opportunity_only") {
      this.handleUpdateFilter(key, false);
    } else {
      this.handleUpdateFilter(key, "");
    }
  }

  private handleClearFilters(): void {
    const clean: SearchFilters = {
      ...DEFAULT_FILTERS,
      backend: this.filters.backend,
      sort_by: this.activeTopic ? "newest" : "relevance",
    };
    this.filters = clean;
    if (this.activeTopic) {
      void this.executeFeed(this.activeTopic, clean, "extractive", Boolean(this.activeQuery));
    } else if (this.activeQuery) {
      void this.executeSearch(this.activeQuery, clean);
    }
  }

  private resetWorkspace(): void {
    this.clearKeyboardNavTimer();
    this.searchAbort?.abort();
    this.synthAbort?.abort();
    this.docAbort?.abort();
    this.queryInput = "";
    this.activeQuery = "";
    this.activeTopic = null;
    this.feedData = null;
    this.searchData = null;
    this.synthData = null;
    this.overviewDismissed = false;
    this.searchError = null;
    this.synthError = null;
    this.loadMoreError = null;
    this.loadingMore = false;
    this.searching = false;
    this.synthLoading = false;
    this.resultLimit = RESULT_PAGE_SIZE;
    this.selectedDoc = null;
    this.docError = null;
    this.docHistory = [];
    this.focusMode = false;
    this.activeCitation = null;
    this.selectMode = false;
    this.checkedIds = [];
    this.filters = { ...DEFAULT_FILTERS, backend: this.filters.backend };
    this.liveStatus = "";
  }

  private handleResetHome(): void {
    this.markHistory("push");
    this.resetWorkspace();
  }

  private handleLoadMore(): void {
    const hits = this.activeTopic ? this.feedData?.hits || [] : this.searchData?.hits || [];
    const next = nextResultLimit(this.resultLimit, hits.length);
    if (!next) return;
    const options: RunOptions = { history: "skip", preserveView: true, limit: next };
    if (this.activeTopic) void this.executeFeed(this.activeTopic, this.filters, "extractive", true, options);
    else if (this.activeQuery) void this.executeSearch(this.activeQuery, this.filters, options);
  }

  private onGlobalKeydown = (e: KeyboardEvent): void => {
    const path = e.composedPath();
    const inInput = path.some(
      (node) =>
        node instanceof HTMLElement &&
        (node.tagName === "INPUT" ||
          node.tagName === "TEXTAREA" ||
          node.tagName === "SELECT" ||
          node.isContentEditable),
    );
    if (e.key === "Escape" && !this.sourcesOpen) {
      if (this.focusMode) {
        this.focusMode = false;
      } else if (this.selectedDoc) {
        this.markHistory("push");
        this.selectedDoc = null;
        this.docHistory = [];
      }
      return;
    }
    if (inInput || this.sourcesOpen) return;

    if (e.key === "/") {
      e.preventDefault();
      return;
    }

    const activeHits = this.activeTopic ? this.feedData?.hits || [] : this.searchData?.hits || [];
    if ((e.key === "j" || e.key === "k") && activeHits.length > 0) {
      e.preventDefault();
      const anchorId = this.pendingNavDocId || this.selectedDoc?.doc_id || null;
      const curIdx = anchorId ? activeHits.findIndex((h) => h.doc_id === anchorId) : -1;
      const nextIdx =
        e.key === "j"
          ? Math.min(activeHits.length - 1, curIdx + 1)
          : curIdx <= 0
            ? 0
            : curIdx - 1;
      const hit = activeHits[nextIdx];
      if (hit) {
        const targetId = hit.doc_id || hit.row_key;
        const canPreview = Boolean(hit.file_preview_url && (hit.preview_mode === "pdf" || hit.doc_type === "pdf"));
        const historyMode = this.selectedDoc ? "replace" : "push";
        if (this.keyboardNavTimer !== null) window.clearTimeout(this.keyboardNavTimer);
        this.pendingNavDocId = targetId;
        this.keyboardNavTimer = window.setTimeout(() => {
          this.keyboardNavTimer = null;
          this.pendingNavDocId = null;
          void this.openDocumentById(targetId, canPreview ? "pdf" : "text", null, false, {
            history: historyMode,
          });
        }, 120);
      }
    }
  };

  private onGlobalKeyup = (e: KeyboardEvent): void => {
    if (e.key !== "/" || this.sourcesOpen) return;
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
    e.preventDefault();
    this.searchBoxEl?.focusInput(true);
  };

  private get snapshotLabel(): string {
    return formatSnapshotDate(this.stats?.built_at);
  }

  private visibleHits(): DocumentItem[] {
    return this.activeTopic ? this.feedData?.hits || [] : this.searchData?.hits || [];
  }

  private canRequestMore(): boolean {
    if (this.searching || this.loadingMore || this.searchError) return false;
    if (!this.activeQuery && !this.activeTopic) return false;
    return nextResultLimit(this.resultLimit, this.visibleHits().length) !== null;
  }

  private loadMoreNote(): string | null {
    const hits = this.visibleHits();
    if (this.searching || this.loadingMore || this.searchError || hits.length === 0) return null;
    if (nextResultLimit(this.resultLimit, hits.length) === null && hits.length >= this.resultLimit && this.resultLimit >= 50) {
      return "已显示前 50 份，可加条件缩小范围";
    }
    return null;
  }

  private getActiveFilterCount(): number {
    return (
      (this.filters.site_id ? 1 : 0) +
      (this.filters.doc_type ? 1 : 0) +
      (this.filters.doc_kind ? 1 : 0) +
      (this.filters.year.trim() ? 1 : 0) +
      (this.filters.attachments_only ? 1 : 0)
    );
  }

  render() {
    const inWorkspace = Boolean(this.activeQuery || this.activeTopic);
    const hasInspector = Boolean(this.selectedDoc || this.docLoading || this.docError);
    const activeFilterCount = this.getActiveFilterCount();

    const sourcesDialog = html`
      <ustc-sources-dialog
        ?open=${this.sourcesOpen}
        ?showDebug=${this.debugMode}
        .initialTab=${this.dialogInitialTab}
        initialDeptFilter=${this.filters.dept_type}
        .health=${this.health}
        .stats=${this.stats}
        .sources=${this.sources}
        backendMode=${this.filters.backend}
        @change-backend=${(e: CustomEvent<{ mode: BackendMode }>) =>
          this.handleUpdateFilter("backend", e.detail.mode)}
        @select-site=${(e: CustomEvent<{ siteId: string }>) => {
          const matched = this.sources.find((s) => s.site_id === e.detail.siteId);
          const nextDept =
            this.filters.dept_type && matched && matched.dept_type !== this.filters.dept_type
              ? ""
              : this.filters.dept_type;
          const next = {
            ...this.filters,
            site_id: e.detail.siteId,
            dept_type: nextDept,
            sort_by: this.activeQuery && !this.activeTopic ? this.filters.sort_by : ("newest" as const),
          };
          this.filters = next;
          if (this.activeQuery && !this.activeTopic) {
            void this.executeSearch(this.activeQuery, next);
          } else {
            void this.executeFeed(this.activeTopic || "all", next);
          }
        }}
        @close-dialog=${() => {
          this.sourcesOpen = false;
          const trigger = this.lastDialogTrigger;
          this.lastDialogTrigger = null;
          queueMicrotask(() => trigger?.focus());
        }}
      ></ustc-sources-dialog>
    `;

    if (!inWorkspace) {
      return html`
        <div class="hero-shell">
          <div class="hero-top">
            <md-text-button
              aria-label="校内常用系统与收录官网"
              @click=${(e: Event) => this.openSourcesDialog("systems", e)}
            >
              <span class="btn-icon">${iconApps()}</span>
              <span>校内系统</span>
            </md-text-button>
          </div>

          <main class="hero-main">
            <div class="brand-hero">
              <img src="/ustc-emblem.png" alt="中国科学技术大学校徽" width="38" height="38" />
              <h1>${APP_NAME}</h1>
            </div>

            <ustc-search-box
              variant="hero"
              value=${this.queryInput}
              ?loading=${this.searching}
              @value-change=${(e: CustomEvent<{ value: string }>) => {
                this.queryInput = e.detail.value;
              }}
              @search-submit=${(e: CustomEvent<{ value: string }>) => {
                const nextF = { ...this.filters, sort_by: "relevance" as const };
                this.filters = nextF;
                void this.executeSearch(e.detail.value, nextF);
              }}
            ></ustc-search-box>

            <div class="chips-section">
              <md-chip-set aria-label="免搜直达高频专题">
                ${FEED_TOPIC_OPTIONS.filter((opt) => HERO_TOPIC_KEYS.has(opt.key)).map(
                  (opt) => html`
                    <md-assist-chip
                      label=${opt.shortLabel}
                      @click=${() => {
                        const nextF = { ...this.filters, sort_by: "newest" as const };
                        this.filters = nextF;
                        void this.executeFeed(opt.key, nextF);
                      }}
                    ></md-assist-chip>
                  `,
                )}
              </md-chip-set>

              ${this.recentQueries.length > 0
                ? html`
                    <div class="recent-row">
                      <span>最近搜索：</span>
                      ${this.recentQueries.map(
                        (q) => html`
                          <button
                            type="button"
                            class="recent-btn"
                            @click=${() => {
                              const nextF = { ...this.filters, sort_by: "relevance" as const };
                              this.filters = nextF;
                              void this.executeSearch(q, nextF);
                            }}
                          >
                            ${q}
                          </button>
                        `,
                      )}
                      <button
                        type="button"
                        class="recent-clear"
                        @click=${() => {
                          this.recentQueries = [];
                          saveRecentQueries([]);
                        }}
                      >
                        清空
                      </button>
                    </div>
                  `
                : nothing}
            </div>
          </main>

          <footer class="hero-footer">
            <button
              type="button"
              class="footer-trigger"
              title="查看索引与引擎状态"
              @click=${(e: Event) => this.openSourcesDialog("advanced", e, true)}
            >
              ${this.sources.length > 0 ? `已收录 ${this.sources.length} 个校内官网` : "校内官网"}${this.snapshotLabel ? ` · 更新于 ${this.snapshotLabel}` : ""}
            </button>
          </footer>
        </div>
        ${sourcesDialog}
        <div role="status" aria-live="polite" class="sr-only">${this.liveStatus}</div>
      `;
    }

    const activeHits = this.activeTopic ? this.feedData?.hits || [] : this.searchData?.hits || [];
    const activeTotal = this.activeTopic
      ? this.feedData?.total_candidates || 0
      : this.searchData?.total_candidates || 0;
    const activeTerms = this.activeTopic ? [] : this.searchData?.terms || [];
    const topicLabel = this.activeTopic ? this.feedData?.topic_label || "专题浏览" : null;
    const hasSynthesis = Boolean(this.synthData || this.synthLoading || this.synthError);
    const activeFilterChips = buildActiveFilterChips(this.filters, this.sources);
    const matchedSystems = !this.activeTopic && this.activeQuery ? matchCampusSystems(this.activeQuery, 3) : [];

    const isSplit = hasInspector && !this.focusMode;

    return html`
      <div class="workspace-shell ${hasInspector ? "has-inspector" : ""} ${isSplit ? "has-split" : ""}">
        <header class="topbar">
          <div class="topbar-inner">
            <button
              type="button"
              class="logo-home"
              title="返回首页"
              @click=${this.handleResetHome}
            >
              <img src="/ustc-emblem.png" alt="USTC" />
              <span class="logo-text">${APP_NAME}</span>
            </button>

            <div class="topbar-search">
              <ustc-search-box
                variant="topbar"
                value=${this.queryInput}
                ?loading=${this.searching}
                @value-change=${(e: CustomEvent<{ value: string }>) => {
                  this.queryInput = e.detail.value;
                }}
                @search-submit=${(e: CustomEvent<{ value: string }>) => {
                  const nextF = { ...this.filters, sort_by: "relevance" as const };
                  this.filters = nextF;
                  void this.executeSearch(e.detail.value, nextF);
                }}
              ></ustc-search-box>
            </div>

            <div class="topbar-right">
              <md-text-button
                aria-label="校内常用系统与收录官网"
                @click=${(e: Event) => this.openSourcesDialog("systems", e)}
              >
                <span class="btn-icon">${iconApps()}</span>
                <span class="sources-label">校内系统</span>
              </md-text-button>
            </div>
          </div>

          <ustc-topic-bar
            .filters=${this.filters}
            .stats=${this.stats}
            .sources=${this.sources}
            .activeFilterCount=${activeFilterCount}
            ?docOpen=${isSplit}
            @open-sources=${(e: Event) => this.openSourcesDialog("sources", e)}
            @select-dept-type=${(e: CustomEvent<{ deptType: string }>) =>
              this.handleSelectDeptType(e.detail.deptType)}
            @update-filter=${(
              e: CustomEvent<{ key: keyof SearchFilters; value: SearchFilters[keyof SearchFilters] }>,
            ) => this.handleUpdateFilter(e.detail.key, e.detail.value)}
            @clear-filters=${this.handleClearFilters}
          ></ustc-topic-bar>
        </header>

        <main class="workspace-body ${hasInspector && !this.focusMode ? "split" : ""}">
          ${!(hasInspector && this.focusMode)
            ? html`
                <div class="results-scroll ${hasInspector ? "mobile-hidden" : ""}">
                  <div class="results-track">
                  <div class="results-column">
                    <h1 class="sr-only">
                      ${this.activeTopic
                        ? `${topicLabel}专题结论`
                        : `${this.activeQuery} 的检索结果`}
                    </h1>

                    ${this.activeTopic
                      ? html`
                          <div class="topic-pills" role="group" aria-label="浏览专题">
                            ${FEED_TOPIC_OPTIONS.map(
                              (opt) => html`
                                <button
                                  type="button"
                                  class="topic-pill"
                                  aria-pressed=${String(this.activeTopic === opt.key)}
                                  @click=${() => {
                                    if (this.activeTopic === opt.key) return;
                                    const nextF =
                                      this.activeTopic === null && this.filters.sort_by === "relevance"
                                        ? { ...this.filters, sort_by: "newest" as const }
                                        : this.filters;
                                    if (nextF !== this.filters) this.filters = nextF;
                                    void this.executeFeed(opt.key, nextF, "extractive", false);
                                  }}
                                >
                                  ${opt.shortLabel}
                                </button>
                              `,
                            )}
                          </div>
                        `
                      : nothing}

                    ${matchedSystems.length > 0
                      ? html`
                          <section class="system-onebox" aria-label="校内系统直达">
                            <div class="onebox-label">校内系统直达</div>
                            <div class="onebox-links">
                              ${matchedSystems.map(
                                (sys) => html`
                                  <a class="onebox-card" href=${sys.url} target="_blank" rel="noreferrer">
                                    <span>${sys.name}</span>
                                    <span class="onebox-detail">${sys.detail}</span>
                                    ${iconOpenInNew()}
                                  </a>
                                `,
                              )}
                            </div>
                          </section>
                        `
                      : nothing}

                    ${!this.searchError && (this.searching || activeHits.length > 0)
                      ? html`
                          <ustc-overview-card
                            .data=${this.synthData}
                            ?loading=${this.synthLoading}
                            .error=${this.synthError}
                            heading=${this.activeTopic
                              ? `专题结论：${topicLabel}`
                              : "检索结论"}
                            ?llmConfigured=${Boolean(this.health?.llm_configured)}
                            .activeCitationIndex=${this.activeCitation?.index ?? null}
                            @select-citation=${(e: CustomEvent<{ citation: SynthesisCitation }>) => {
                              const cit = e.detail.citation;
                              this.activeCitation = cit;
                              this.focusMode = false;
                              if (this.selectedDoc && this.selectedDoc.doc_id === cit.doc_id) {
                                this.inspectorTab = "text";
                              } else {
                                void this.openDocumentById(cit.doc_id, "text", cit, false);
                              }
                            }}
                            @open-doc-id=${(
                              e: CustomEvent<{ docId: string; preferredTab?: "text" | "pdf" | "relations" }>,
                            ) => void this.openDocumentById(e.detail.docId, e.detail.preferredTab ?? "text", null, false)}
                            @retry-llm=${() =>
                              void this.triggerManualSynthesis(
                                "llm",
                                this.checkedIds.length > 0 ? this.checkedIds : undefined,
                              )}
                            @retry-synthesis=${() =>
                              void this.triggerManualSynthesis(
                                "extractive",
                                this.checkedIds.length > 0 ? this.checkedIds : undefined,
                              )}
                            @close-panel=${() => {
                              this.overviewDismissed = true;
                              this.synthAbort?.abort();
                              this.synthLoading = false;
                              this.synthData = null;
                              this.synthError = null;
                              this.activeCitation = null;
                            }}
                          ></ustc-overview-card>
                        `
                      : nothing}

                    <ustc-result-list
                      query=${this.activeQuery}
                      .topicLabel=${topicLabel}
                      .terms=${activeTerms}
                      .totalCandidates=${activeTotal}
                      .hits=${activeHits}
                      ?loading=${this.searching}
                      .error=${this.searchError}
                      ?hasSynthesis=${hasSynthesis}
                      ?hasActiveFilters=${activeFilterCount > 0 || Boolean(this.filters.dept_type)}
                      .activeFilterChips=${activeFilterChips}
                      .sortBy=${this.filters.sort_by}
                      ?showSortToggle=${!this.activeTopic}
                      ?selectMode=${this.selectMode}
                      .selectedDocId=${this.pendingNavDocId || this.selectedDoc?.doc_id || null}
                      .checkedIds=${this.checkedIds}
                      @toggle-sort=${() =>
                        this.handleUpdateFilter("sort_by", this.filters.sort_by === "newest" ? "relevance" : "newest")}
                      @remove-filter=${(e: CustomEvent<{ key: ActiveFilterChip["key"] }>) =>
                        this.handleRemoveFilter(e.detail.key)}
                      @filter-site=${(e: CustomEvent<{ siteId: string }>) =>
                        this.handleUpdateFilter("site_id", e.detail.siteId)}
                      @filter-dept-type=${(e: CustomEvent<{ deptType: string }>) =>
                        this.handleSelectDeptType(e.detail.deptType)}
                      @toggle-select-mode=${() => {
                        this.selectMode = !this.selectMode;
                        this.checkedIds = [];
                      }}
                      @toggle-checked=${(e: CustomEvent<{ docId: string }>) => {
                        const id = e.detail.docId;
                        this.checkedIds = this.checkedIds.includes(id)
                          ? this.checkedIds.filter((x) => x !== id)
                          : [...this.checkedIds, id];
                      }}
                      @select-doc=${(
                        e: CustomEvent<{ doc: DocumentItem; preferredTab?: "text" | "pdf" | "relations" }>,
                      ) =>
                        void this.openDocumentById(
                          e.detail.doc.doc_id || e.detail.doc.row_key,
                          e.detail.preferredTab ?? "text",
                          null,
                          false,
                        )}
                      @open-doc-id=${(
                        e: CustomEvent<{ docId: string; preferredTab?: "text" | "pdf" | "relations" }>,
                      ) => void this.openDocumentById(e.detail.docId, e.detail.preferredTab ?? "text", null, false)}
                      @trigger-synthesis=${() =>
                        void this.triggerManualSynthesis(
                          "extractive",
                          this.checkedIds.length > 0 ? this.checkedIds : undefined,
                        )}
                      @synthesize-checked=${() => void this.triggerManualSynthesis("extractive", this.checkedIds)}
                      @reset-filters=${this.handleClearFilters}
                      ?canLoadMore=${this.canRequestMore()}
                      ?loadingMore=${this.loadingMore}
                      .loadMoreError=${this.loadMoreError}
                      .loadMoreNote=${this.loadMoreNote()}
                      @load-more=${() => this.handleLoadMore()}
                      @retry-search=${() => {
                        if (this.activeTopic) {
                          void this.executeFeed(this.activeTopic, this.filters);
                        } else {
                          void this.executeSearch(this.activeQuery, this.filters);
                        }
                      }}
                    ></ustc-result-list>
                  </div>
                  </div>
                </div>
              `
            : nothing}

          ${hasInspector
            ? html`
                <div class="inspector-slot">
                  <ustc-doc-inspector
                    .doc=${this.selectedDoc}
                    ?loading=${this.docLoading}
                    .error=${this.docError}
                    activeTab=${this.inspectorTab}
                    ?focusMode=${this.focusMode}
                    ?modalOverlayOpen=${this.sourcesOpen}
                    ?canGoBack=${this.docHistory.length > 0}
                    ?llmConfigured=${Boolean(this.health?.llm_configured)}
                    backend=${this.filters.backend}
                    .activeCitation=${this.activeCitation}
                    .searchTerms=${activeTerms}
                    @tab-change=${(e: CustomEvent<{ tab: "text" | "pdf" | "relations" }>) => {
                      this.inspectorTab = e.detail.tab;
                    }}
                    @toggle-focus=${() => {
                      this.focusMode = !this.focusMode;
                    }}
                    @go-back=${() => void this.goBackDoc()}
                    @open-doc-id=${(
                      e: CustomEvent<{ docId: string; preferredTab?: "text" | "pdf" | "relations" }>,
                    ) => {
                      this.focusMode = false;
                      void this.openDocumentById(
                        e.detail.docId,
                        e.detail.preferredTab ?? "text",
                        null,
                        true,
                      );
                    }}
                    @clear-citation=${() => {
                      this.activeCitation = null;
                    }}
                    @retry-doc=${() => {
                      if (this.lastDocRequest) {
                        const req = this.lastDocRequest;
                        void this.openDocumentById(req.id, req.tab, req.citation, req.pushHistory);
                      }
                    }}
                    @close-doc=${() => {
                      this.markHistory("push");
                      this.focusMode = false;
                      this.selectedDoc = null;
                      this.docError = null;
                      this.docHistory = [];
                    }}
                  ></ustc-doc-inspector>
                </div>
              `
            : nothing}
        </main>
      </div>
      ${sourcesDialog}
      <div role="status" aria-live="polite" class="sr-only">${this.liveStatus}</div>
    `;
  }
}
