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
import { iconDatabase } from "./lib/icons";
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
      font-size: 1.75rem;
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
      --md-assist-chip-label-text-size: 0.8125rem;
      --md-assist-chip-outline-color: var(--md-sys-color-outline-variant);
    }
    .recent-row {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: center;
      gap: 6px;
      font-size: 0.75rem;
      color: var(--md-sys-color-on-surface-variant);
    }
    .recent-btn,
    .recent-clear {
      height: 28px;
      padding: 0 10px;
      border-radius: var(--md-sys-shape-corner-full);
      border: none;
      font-size: 0.75rem;
      cursor: pointer;
      transition: background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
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
      font-size: 0.75rem;
      color: var(--md-sys-color-on-surface-variant);
      font-variant-numeric: tabular-nums;
    }
    .workspace-shell {
      height: 100dvh;
      display: flex;
      flex-direction: column;
      overflow: hidden;
    }
    header.topbar {
      flex-shrink: 0;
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
      font-size: 0.9375rem;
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
    .results-column {
      max-width: 760px;
      width: 100%;
      margin: 0 auto;
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 16px;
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
  @state() private activeCitation: SynthesisCitation | null = null;
  @state() private liveStatus = "";

  @query("ustc-search-box") private searchBoxEl?: UstcSearchBox;

  private searchAbort?: AbortController;
  private synthAbort?: AbortController;
  private docAbort?: AbortController;
  private lastDocRequest: {
    id: string;
    tab: "text" | "pdf" | "relations";
    citation: SynthesisCitation | null;
    pushHistory: boolean;
  } | null = null;

  connectedCallback(): void {
    super.connectedCallback();
    window.addEventListener("keydown", this.onGlobalKeydown);
    void this.refreshMetadata(this.filters.backend);
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    window.removeEventListener("keydown", this.onGlobalKeydown);
    this.searchAbort?.abort();
    this.synthAbort?.abort();
    this.docAbort?.abort();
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
  ): Promise<void> {
    this.searchAbort?.abort();
    this.synthAbort?.abort();
    const ctrl = new AbortController();
    this.searchAbort = ctrl;

    this.activeTopic = topic;
    if (!preserveQuery) {
      this.activeQuery = "";
      this.queryInput = "";
      this.searchData = null;
    }
    this.searching = true;
    this.synthLoading = true;
    this.searchError = null;
    this.synthError = null;
    this.focusMode = false;
    this.activeCitation = null;
    this.selectMode = false;
    this.checkedIds = [];
    this.docHistory = [];
    this.liveStatus = "正在整理专题结论与列表";

    try {
      const res = await getFeed(topic, nextFilters, {
        limit: 25,
        synthesisMode,
        includeSynthesis: true,
        signal: ctrl.signal,
      });
      if (ctrl.signal.aborted) return;
      this.feedData = res;
      this.synthData = res.synthesis;
      if (this.selectedDoc && !res.hits.some((h) => h.doc_id === this.selectedDoc?.doc_id)) {
        this.selectedDoc = null;
      }
      this.liveStatus = `${res.topic_label}共约 ${res.total_candidates} 份文档`;
    } catch (err) {
      if (ctrl.signal.aborted) return;
      const msg = err instanceof Error ? err.message : "专题加载失败";
      this.searchError = msg;
      this.synthError = msg;
      this.liveStatus = `专题加载失败：${msg}`;
    } finally {
      if (this.searchAbort === ctrl) {
        this.searching = false;
        this.synthLoading = false;
      }
    }
  }

  private async executeSearch(q: string, nextFilters: SearchFilters): Promise<void> {
    const trimmed = q.trim();
    if (!trimmed) return;
    this.searchAbort?.abort();
    this.synthAbort?.abort();
    const sCtrl = new AbortController();
    const syCtrl = new AbortController();
    this.searchAbort = sCtrl;
    this.synthAbort = syCtrl;

    this.recordRecentQuery(trimmed);
    this.activeTopic = null;
    this.feedData = null;
    this.activeQuery = trimmed;
    this.queryInput = trimmed;
    this.searching = true;
    this.synthLoading = true;
    this.searchError = null;
    this.synthError = null;
    this.focusMode = false;
    this.synthData = null;
    this.activeCitation = null;
    this.selectMode = false;
    this.checkedIds = [];
    this.docHistory = [];
    this.liveStatus = `正在检索“${trimmed}”并生成结论`;

    const sTask = (async () => {
      try {
        const res = await searchDocs(trimmed, nextFilters, 25, sCtrl.signal);
        if (sCtrl.signal.aborted) return;
        this.searchData = res;
        if (this.selectedDoc && !res.hits.some((h) => h.doc_id === this.selectedDoc?.doc_id)) {
          this.selectedDoc = null;
        }
        this.liveStatus = `找到约 ${res.total_candidates} 份关于“${trimmed}”的文档`;
      } catch (err) {
        if (sCtrl.signal.aborted) return;
        const msg = err instanceof Error ? err.message : "搜索失败";
        this.searchError = msg;
      } finally {
        if (this.searchAbort === sCtrl) this.searching = false;
      }
    })();

    const syTask = (async () => {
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
  ): Promise<void> {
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

  private handleResetHome(): void {
    this.searchAbort?.abort();
    this.synthAbort?.abort();
    this.docAbort?.abort();
    this.queryInput = "";
    this.activeQuery = "";
    this.activeTopic = null;
    this.feedData = null;
    this.searchData = null;
    this.synthData = null;
    this.searchError = null;
    this.synthError = null;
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
        this.selectedDoc = null;
        this.docHistory = [];
      }
      return;
    }
    if (inInput || this.sourcesOpen) return;

    if (e.key === "/") {
      e.preventDefault();
      this.searchBoxEl?.focusInput(true);
      return;
    }

    const activeHits = this.activeTopic ? this.feedData?.hits || [] : this.searchData?.hits || [];
    if ((e.key === "j" || e.key === "k") && activeHits.length > 0) {
      e.preventDefault();
      const curIdx = this.selectedDoc
        ? activeHits.findIndex((h) => h.doc_id === this.selectedDoc?.doc_id)
        : -1;
      const nextIdx =
        e.key === "j"
          ? Math.min(activeHits.length - 1, curIdx + 1)
          : curIdx <= 0
            ? 0
            : curIdx - 1;
      const hit = activeHits[nextIdx];
      if (hit) {
        const canPreview = Boolean(hit.file_preview_url && (hit.preview_mode === "pdf" || hit.doc_type === "pdf"));
        void this.openDocumentById(hit.doc_id || hit.row_key, canPreview ? "pdf" : "text", null, false);
      }
    }
  };

  private getActiveFilterCount(): number {
    return (
      (this.filters.site_id ? 1 : 0) +
      (this.filters.dept_type ? 1 : 0) +
      (this.filters.doc_type ? 1 : 0) +
      (this.filters.doc_kind ? 1 : 0) +
      (this.filters.year.trim() ? 1 : 0) +
      (this.filters.opportunity_only ? 1 : 0) +
      (this.filters.attachments_only ? 1 : 0) +
      (this.filters.sort_by === "newest" && !this.activeTopic ? 1 : 0)
    );
  }

  render() {
    const inWorkspace = Boolean(this.activeQuery || this.activeTopic);
    const hasInspector = Boolean(this.selectedDoc || this.docLoading || this.docError);
    const activeFilterCount = this.getActiveFilterCount();

    const sourcesDialog = html`
      <ustc-sources-dialog
        ?open=${this.sourcesOpen}
        .health=${this.health}
        .stats=${this.stats}
        .sources=${this.sources}
        backendMode=${this.filters.backend}
        @change-backend=${(e: CustomEvent<{ mode: BackendMode }>) =>
          this.handleUpdateFilter("backend", e.detail.mode)}
        @select-site=${(e: CustomEvent<{ siteId: string }>) => {
          const next = {
            ...this.filters,
            site_id: e.detail.siteId,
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
        }}
      ></ustc-sources-dialog>
    `;

    if (!inWorkspace) {
      return html`
        <div class="hero-shell">
          <div class="hero-top">
            <md-text-button
              @click=${() => {
                this.sourcesOpen = true;
              }}
            >
              <span class="btn-icon">${iconDatabase()}</span>
              <span>${this.sources.length > 0 ? `收录站点 ${this.sources.length}` : "收录站点"}</span>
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
            覆盖教务处、研究生院、学工在线及各院系共 ${this.sources.length > 0 ? this.sources.length : "多个"} 个公开官网，仅供校内信息查询与核对原文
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

    return html`
      <div class="workspace-shell">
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
                @click=${() => {
                  this.sourcesOpen = true;
                }}
              >
                <span class="btn-icon">${iconDatabase()}</span>
                <span class="sources-label">收录站点</span>
                ${this.sources.length > 0 ? html`<span> ${this.sources.length}</span>` : nothing}
              </md-text-button>
            </div>
          </div>

          <ustc-topic-bar
            activeQuery=${this.activeQuery}
            .activeTopic=${this.activeTopic}
            .filters=${this.filters}
            .stats=${this.stats}
            .sources=${this.sources}
            .activeFilterCount=${activeFilterCount}
            @select-topic=${(e: CustomEvent<{ topic: FeedTopic }>) => {
              const nextF =
                this.activeTopic === null && this.filters.sort_by === "relevance"
                  ? { ...this.filters, sort_by: "newest" as const }
                  : this.filters;
              if (nextF !== this.filters) this.filters = nextF;
              void this.executeFeed(e.detail.topic, nextF, "extractive", Boolean(this.activeQuery));
            }}
            @return-search=${() => {
              if (this.activeQuery) {
                const nextF = { ...this.filters, sort_by: "relevance" as const };
                this.filters = nextF;
                void this.executeSearch(this.activeQuery, nextF);
              }
            }}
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
                  <div class="results-column">
                    <h1 class="sr-only">
                      ${this.activeTopic
                        ? `${topicLabel}专题结论`
                        : `${this.activeQuery} 的检索结果`}
                    </h1>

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
                        this.synthData = null;
                        this.synthError = null;
                        this.activeCitation = null;
                      }}
                    ></ustc-overview-card>

                    <ustc-result-list
                      query=${this.activeQuery}
                      .topicLabel=${topicLabel}
                      .terms=${activeTerms}
                      .totalCandidates=${activeTotal}
                      .hits=${activeHits}
                      ?loading=${this.searching}
                      .error=${this.searchError}
                      ?hasSynthesis=${hasSynthesis}
                      ?hasActiveFilters=${activeFilterCount > 0}
                      ?selectMode=${this.selectMode}
                      .selectedDocId=${this.selectedDoc?.doc_id || null}
                      .checkedIds=${this.checkedIds}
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
