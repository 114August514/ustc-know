import { LitElement, css, html, nothing } from "lit";
import { customElement, property } from "lit/decorators.js";
import "@material/web/button/filled-tonal-button.js";
import "@material/web/button/outlined-button.js";
import "@material/web/button/text-button.js";
import "@material/web/checkbox/checkbox.js";
import "@material/web/progress/linear-progress.js";
import { DEPT_TYPE_LABELS, DOC_KIND_LABELS, FEED_TOPIC_OPTIONS, formatDocType } from "../api";
import { renderHighlighted } from "../lib/highlight";
import { iconAttach, iconClock, iconClose, iconDownload } from "../lib/icons";
import { cleanSnippet, describeDeadline, formatUserError, type ActiveFilterChip } from "../lib/view-model";
import type { DocumentItem, FeedTopic } from "../types";

const PARSE_STATUS_TEXT: Record<string, string> = {
  unreadable_scan: "扫描版",
  js_only: "需前往官网",
  metadata_only: "仅收录标题",
  failed: "正文待解析",
};

const PREVIEWABLE_TYPES = new Set(["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx"]);

@customElement("ustc-result-list")
export class UstcResultList extends LitElement {
  static styles = css`
    *,
    *::before,
    *::after {
      box-sizing: border-box;
    }
    :host {
      display: block;
      width: 100%;
    }
    :host([hidden]) {
      display: none;
    }
    .toolbar {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px 12px;
      margin-bottom: 10px;
      font-size: var(--md-sys-typescale-body-medium-size);
      color: var(--md-sys-color-on-surface-variant);
      font-variant-numeric: tabular-nums;
    }
    .topic-pills {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
      margin-bottom: 12px;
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
    .toolbar-summary {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px 10px;
    }
    .toolbar strong {
      color: var(--md-sys-color-on-surface);
      font-weight: 600;
    }
    .toolbar-actions {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
      --md-text-button-container-height: 32px;
      --md-filled-tonal-button-container-height: 32px;
    }
    .active-filters {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 6px;
      margin-bottom: 10px;
    }
    .active-chip {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      min-height: 28px;
      padding: 2px 10px;
      border: none;
      border-radius: var(--md-sys-shape-corner-full);
      background: var(--md-sys-color-primary-container);
      color: var(--md-sys-color-on-primary-container);
      font-size: var(--md-sys-typescale-label-medium-size);
      font-weight: 500;
      cursor: pointer;
      transition: background-color var(--md-sys-motion-duration-short2) var(--md-sys-motion-easing-standard);
    }
    .active-chip:hover {
      background: var(--md-sys-color-secondary-container);
    }
    .active-chip svg {
      width: 14px;
      height: 14px;
      flex-shrink: 0;
    }
    .clear-chips-btn {
      border: none;
      background: none;
      min-height: 28px;
      padding: 2px 8px;
      border-radius: var(--md-sys-shape-corner-small);
      color: var(--md-sys-color-on-surface-variant);
      font-size: var(--md-sys-typescale-label-medium-size);
      cursor: pointer;
    }
    .clear-chips-btn:hover {
      color: var(--md-sys-color-primary);
      background: var(--md-sys-color-surface-container-low);
    }
    .site-filter-btn {
      border: none;
      background: none;
      padding: 0;
      margin: 0;
      font-size: inherit;
      font-weight: 500;
      color: var(--md-sys-color-on-surface);
      cursor: pointer;
      border-radius: var(--md-sys-shape-corner-extra-small);
    }
    .site-filter-btn:hover {
      color: var(--md-sys-color-primary);
      text-decoration: underline;
    }
    .dept-filter-btn {
      border: none;
      background: none;
      padding: 0;
      margin: 0;
      font-size: inherit;
      color: var(--md-sys-color-on-surface-variant);
      cursor: pointer;
      border-radius: var(--md-sys-shape-corner-extra-small);
    }
    .dept-filter-btn:hover {
      color: var(--md-sys-color-primary);
      text-decoration: underline;
    }
    .sort-toggle {
      display: inline-flex;
      align-items: center;
      gap: 4px;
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
    .sort-toggle:hover {
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-on-surface);
    }
    .sort-toggle.newest {
      background: var(--md-sys-color-primary-container);
      border-color: transparent;
      color: var(--md-sys-color-on-primary-container);
    }
    .active-chip:focus-visible,
    .clear-chips-btn:focus-visible,
    .site-filter-btn:focus-visible,
    .dept-filter-btn:focus-visible,
    .sort-toggle:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
    }
    @media (pointer: coarse) {
      .active-chip,
      .clear-chips-btn,
      .sort-toggle {
        min-height: 36px;
      }
    }
    mark {
      background-color: var(--ustc-mark-bg);
      color: var(--ustc-mark-fg);
      border-radius: var(--md-sys-shape-corner-extra-small);
      padding: 0 2px;
    }
    .partial-note {
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface-container-low);
      border: 1px solid var(--md-sys-color-outline-variant);
      padding: 10px 14px;
      margin-bottom: 10px;
      font-size: var(--md-sys-typescale-body-medium-size);
      line-height: 1.5;
      color: var(--md-sys-color-on-surface-variant);
    }
    .partial-note strong {
      color: var(--md-sys-color-on-surface);
      font-weight: 600;
    }
    .shimmer-list {
      display: grid;
      gap: 18px;
      padding: 8px 0;
    }
    .shimmer-row {
      display: grid;
      gap: 8px;
    }
    .shimmer {
      height: 12px;
      border-radius: var(--md-sys-shape-corner-extra-small);
      background: var(--md-sys-color-surface-container-high);
    }
    .shimmer.title {
      height: 18px;
      width: 68%;
    }
    .shimmer.meta {
      width: 44%;
    }
    .shimmer.body {
      width: 92%;
    }
    .state-box {
      border-radius: var(--md-sys-shape-corner-large);
      background: var(--md-sys-color-surface-container-low);
      padding: 20px;
      text-align: center;
      font-size: var(--md-sys-typescale-body-medium-size);
      color: var(--md-sys-color-on-surface-variant);
    }
    .state-box.error {
      background: var(--md-sys-color-error-container);
      color: var(--md-sys-color-on-error-container);
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      text-align: left;
    }
    .state-box h2 {
      margin: 0 0 6px;
      font-size: var(--md-sys-typescale-title-medium-size);
      color: var(--md-sys-color-on-surface);
    }
    ul.serp {
      list-style: none;
      margin: 0;
      padding: 0;
      display: grid;
      grid-template-columns: minmax(0, 1fr);
      gap: 6px;
      min-width: 0;
    }
    li.serp-item {
      border-radius: var(--md-sys-shape-corner-large);
      padding: 14px 16px;
      cursor: pointer;
      min-width: 0;
      max-width: 100%;
      overflow: hidden;
      transition:
        background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard),
        box-shadow var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    li.serp-item:hover {
      background: var(--md-sys-color-surface-container-low);
    }
    li.serp-item.selected {
      background: var(--md-sys-color-surface-container);
      box-shadow: inset 0 0 0 1px var(--md-sys-color-primary-container);
    }
    .item-top {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 12px;
      min-width: 0;
      max-width: 100%;
    }
    .item-main {
      min-width: 0;
      flex: 1;
    }
    .breadcrumb {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 4px 10px;
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
      margin-bottom: 4px;
      font-variant-numeric: tabular-nums;
    }
    .source-crumb {
      display: inline-flex;
      align-items: center;
      gap: 6px;
    }
    .site-avatar {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 22px;
      height: 22px;
      border-radius: var(--md-sys-shape-corner-full);
      background: var(--md-sys-color-surface-container-high);
      color: var(--md-sys-color-primary);
      font-size: var(--md-sys-typescale-label-medium-size);
      font-weight: 700;
      flex-shrink: 0;
    }
    .site-name {
      font-weight: 500;
      color: var(--md-sys-color-on-surface);
    }
    .missing-tag {
      color: var(--md-sys-color-error);
    }
    .title-line {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 6px 8px;
    }
    .check-wrap {
      display: inline-flex;
      align-items: center;
      vertical-align: middle;
      margin-right: 4px;
    }
    .title-btn {
      background: none;
      border: none;
      padding: 0;
      margin: 0;
      text-align: left;
      font-size: var(--md-sys-typescale-title-large-size);
      font-weight: 500;
      line-height: 1.4;
      color: var(--md-sys-color-primary);
      cursor: pointer;
      max-width: 100%;
      overflow-wrap: anywhere;
      word-break: break-word;
      border-radius: var(--md-sys-shape-corner-extra-small);
    }
    .title-btn:hover {
      text-decoration: underline;
    }
    .title-btn:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
    }
    .signal-tag {
      display: inline-flex;
      align-items: center;
      height: 22px;
      padding: 0 7px;
      border-radius: var(--md-sys-shape-corner-small);
      font-size: var(--md-sys-typescale-label-medium-size);
      font-weight: 600;
      flex-shrink: 0;
    }
    .signal-tag.deadline {
      background: var(--md-sys-color-primary-container);
      color: var(--md-sys-color-on-primary-container);
    }
    .signal-tag.form {
      background: var(--md-sys-color-secondary-container);
      color: var(--md-sys-color-on-secondary-container);
    }
    .newer-btn {
      background: none;
      border: none;
      padding: 0;
      cursor: pointer;
      color: var(--md-sys-color-primary);
      font-size: var(--md-sys-typescale-label-medium-size);
      font-weight: 600;
    }
    .newer-btn:hover {
      text-decoration: underline;
    }
    .newer-btn:focus-visible,
    .att-btn:focus-visible,
    .att-dl:focus-visible,
    .att-chip.link-btn:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
      border-radius: var(--md-sys-shape-corner-extra-small);
    }
    .deadline-row {
      margin: 6px 0 0;
      display: flex;
      align-items: center;
      gap: 6px;
      min-width: 0;
      max-width: 100%;
      font-size: var(--md-sys-typescale-body-medium-size);
      font-weight: 500;
      color: var(--md-sys-color-on-surface);
      font-variant-numeric: tabular-nums;
    }
    .deadline-row .clock {
      display: inline-flex;
      color: var(--md-sys-color-primary);
      flex-shrink: 0;
    }
    .deadline-row.past,
    .deadline-row.undated,
    .deadline-row.incomplete,
    .deadline-row.plain {
      color: var(--md-sys-color-on-surface-variant);
      font-weight: 400;
    }
    .deadline-row.past .clock,
    .deadline-row.undated .clock,
    .deadline-row.incomplete .clock,
    .deadline-row.plain .clock {
      color: var(--md-sys-color-on-surface-variant);
    }
    .access-note {
      margin: 6px 0 0;
      font-size: var(--md-sys-typescale-body-small-size);
      line-height: 1.5;
      color: var(--md-sys-color-on-surface-variant);
    }
    .load-more {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: center;
      gap: 10px;
      margin-top: 8px;
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
    }
    md-linear-progress {
      width: 100%;
      --md-linear-progress-active-indicator-color: var(--md-sys-color-primary);
    }
    .deadline-text {
      flex: 1;
      min-width: 0;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .snippet {
      margin: 6px 0 0;
      font-size: var(--md-sys-typescale-body-medium-size);
      line-height: 1.6;
      color: var(--md-sys-color-on-surface-variant);
      display: -webkit-box;
      -webkit-line-clamp: 2;
      -webkit-box-orient: vertical;
      overflow: hidden;
    }
    .attachments {
      margin-top: 8px;
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }
    .att-chip {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      min-height: 28px;
      max-width: 100%;
      background: var(--md-sys-color-surface-container);
      border-radius: var(--md-sys-shape-corner-small);
      padding: 2px 10px;
      font-size: var(--md-sys-typescale-label-medium-size);
    }
    .att-chip.link-btn {
      border: none;
      cursor: pointer;
      color: var(--md-sys-color-primary);
      font-weight: 500;
      transition: background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    .att-chip.link-btn:hover {
      background: var(--md-sys-color-surface-container-high);
    }
    .att-btn {
      background: none;
      border: none;
      min-height: 28px;
      padding: 2px 0;
      cursor: pointer;
      color: var(--md-sys-color-primary);
      min-width: 0;
      max-width: min(220px, 56vw);
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      text-align: left;
      font-size: inherit;
    }
    .att-btn:hover {
      text-decoration: underline;
    }
    .att-ext {
      color: var(--md-sys-color-on-surface-variant);
      font-size: var(--md-sys-typescale-label-medium-size);
      flex-shrink: 0;
    }
    .att-dl {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 28px;
      min-height: 28px;
      color: var(--md-sys-color-on-surface-variant);
      text-decoration: none;
    }
    @media (pointer: coarse) {
      .att-chip,
      .att-btn,
      .att-dl {
        min-height: 36px;
      }
      .att-dl {
        min-width: 36px;
      }
    }
    .att-dl:hover {
      color: var(--md-sys-color-primary);
    }
    .dl-action {
      flex-shrink: 0;
      --md-text-button-container-height: 32px;
    }
    .dl-icon {
      display: inline-flex;
      margin-right: 4px;
      vertical-align: middle;
    }
  `;

  @property({ type: String }) query = "";
  @property({ type: String }) activeTopic: FeedTopic | null = null;
  @property({ type: String }) topicLabel: string | null = null;
  @property({ type: Array }) terms: string[] = [];
  @property({ type: Number }) totalCandidates = 0;
  @property({ type: Array }) hits: DocumentItem[] = [];
  @property({ type: Boolean }) loading = false;
  @property({ type: String }) error: string | null = null;
  @property({ type: Boolean }) hasSynthesis = false;
  @property({ type: Boolean }) hasActiveFilters = false;
  @property({ type: Array }) activeFilterChips: ActiveFilterChip[] = [];
  @property({ type: String }) sortBy: "relevance" | "newest" = "relevance";
  @property({ type: Boolean }) showSortToggle = false;
  @property({ type: Boolean }) selectMode = false;
  @property({ type: String }) selectedDocId: string | null = null;
  @property({ type: Array }) checkedIds: string[] = [];
  @property({ type: Boolean }) canLoadMore = false;
  @property({ type: Boolean }) loadingMore = false;
  @property({ type: String }) loadMoreError: string | null = null;
  @property({ type: String }) loadMoreNote: string | null = null;

  private openHit(hit: DocumentItem): void {
    const canPreview = Boolean(hit.file_preview_url && (hit.preview_mode === "pdf" || hit.doc_type === "pdf"));
    const preferredTab = canPreview ? "pdf" : "text";
    this.dispatchEvent(
      new CustomEvent("select-doc", { detail: { doc: hit, preferredTab }, bubbles: true, composed: true }),
    );
  }

  private openDocId(docId: string, preferredTab: "text" | "pdf" | "relations"): void {
    this.dispatchEvent(
      new CustomEvent("open-doc-id", { detail: { docId, preferredTab }, bubbles: true, composed: true }),
    );
  }

  private handleRowClick(e: Event, hit: DocumentItem): void {
    const target = e.target as HTMLElement | null;
    if (target?.closest("a, button, md-checkbox, md-text-button")) return;
    this.openHit(hit);
  }

  render() {
    const cleanTerms = this.terms.map((t) => t.trim()).filter(Boolean);
    const hasMatchTelemetry = this.hits.some((h) => Array.isArray(h.matched_terms));
    const coveredTerms = new Set<string>();
    for (const hit of this.hits) {
      for (const term of hit.matched_terms || []) {
        coveredTerms.add(term.toLowerCase());
      }
    }
    const missingFromAll =
      !this.topicLabel && cleanTerms.length > 0 && this.hits.length > 0 && hasMatchTelemetry
        ? cleanTerms.filter((t) => !coveredTerms.has(t.toLowerCase()))
        : [];
    const missingFromAllSet = new Set(missingFromAll.map((t) => t.toLowerCase()));

    return html`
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
                      this.dispatchEvent(
                        new CustomEvent("select-topic", {
                          detail: { topic: opt.key },
                          bubbles: true,
                          composed: true,
                        }),
                      );
                    }}
                  >
                    ${opt.shortLabel}
                  </button>
                `,
              )}
            </div>
          `
        : nothing}
      <div class="toolbar">
        <div class="toolbar-summary">
          ${!this.loading && !this.error && this.totalCandidates > 0
            ? this.hasActiveFilters
              ? html`
                  <strong>符合筛选的 ${this.hits.length} 份</strong>
                  <span>共约 ${this.totalCandidates.toLocaleString()} 份候选</span>
                `
              : html`
                  <span>找到约 ${this.totalCandidates.toLocaleString()} 份结果</span>
                  ${this.totalCandidates > this.hits.length
                    ? html`<span>显示前 ${this.hits.length} 份</span>`
                    : nothing}
                `
            : this.loading
              ? html`<span>${this.topicLabel ? `正在加载${this.topicLabel}…` : "正在检索校内官网…"}</span>`
              : nothing}
        </div>

        <div class="toolbar-actions">
          ${this.selectMode
            ? html`
                <strong>已选 ${this.checkedIds.length} 篇</strong>
                <md-filled-tonal-button
                  ?disabled=${this.checkedIds.length === 0}
                  @click=${() =>
                    this.dispatchEvent(new CustomEvent("synthesize-checked", { bubbles: true, composed: true }))}
                >
                  汇总所选
                </md-filled-tonal-button>
                <md-text-button
                  @click=${() =>
                    this.dispatchEvent(new CustomEvent("toggle-select-mode", { bubbles: true, composed: true }))}
                >
                  取消
                </md-text-button>
              `
            : !this.loading && !this.error && this.hits.length > 0
              ? html`
                  ${this.showSortToggle
                    ? html`
                        <button
                          type="button"
                          class="sort-toggle ${this.sortBy === "newest" ? "newest" : ""}"
                          aria-pressed=${String(this.sortBy === "newest")}
                          title=${this.sortBy === "newest" ? "当前按最新发布排序，点击切回按相关度" : "当前按相关度排序，点击按最新发布排序"}
                          @click=${() =>
                            this.dispatchEvent(new CustomEvent("toggle-sort", { bubbles: true, composed: true }))}
                        >
                          ${this.sortBy === "newest" ? "最新发布" : "按相关度"}
                        </button>
                      `
                    : nothing}
                  <md-text-button
                    @click=${() =>
                      this.dispatchEvent(new CustomEvent("toggle-select-mode", { bubbles: true, composed: true }))}
                  >
                    多选汇总
                  </md-text-button>
                  ${!this.hasSynthesis
                    ? html`
                        <md-filled-tonal-button
                          @click=${() =>
                            this.dispatchEvent(
                              new CustomEvent("trigger-synthesis", { bubbles: true, composed: true }),
                            )}
                        >
                          总结要点
                        </md-filled-tonal-button>
                      `
                    : nothing}
                `
              : nothing}
        </div>
      </div>

      ${this.activeFilterChips.length > 0
        ? html`
            <div class="active-filters" role="group" aria-label="当前生效的筛选条件">
              ${this.activeFilterChips.map(
                (chip) => html`
                  <button
                    type="button"
                    class="active-chip"
                    aria-label=${`移除筛选：${chip.label}`}
                    @click=${() =>
                      this.dispatchEvent(
                        new CustomEvent("remove-filter", {
                          detail: { key: chip.key },
                          bubbles: true,
                          composed: true,
                        }),
                      )}
                  >
                    <span>${chip.label}</span>
                    ${iconClose()}
                  </button>
                `,
              )}
              ${this.activeFilterChips.length >= 2
                ? html`
                    <button
                      type="button"
                      class="clear-chips-btn"
                      @click=${() =>
                        this.dispatchEvent(new CustomEvent("reset-filters", { bubbles: true, composed: true }))}
                    >
                      清除全部
                    </button>
                  `
                : nothing}
            </div>
          `
        : nothing}

      ${this.loading && !this.loadingMore
        ? html`
            <div class="shimmer-list" aria-busy="true">
              ${[1, 2, 3, 4].map(
                () => html`
                  <div class="shimmer-row">
                    <div class="shimmer meta"></div>
                    <div class="shimmer title"></div>
                    <div class="shimmer body"></div>
                  </div>
                `,
              )}
            </div>
          `
        : nothing}

      ${!this.loading && !this.loadingMore && this.error
        ? html`
            <div class="state-box error" role="alert">
              <div>
                <div><strong>搜索服务暂未就绪</strong></div>
                <div>${formatUserError(this.error)}</div>
              </div>
              <md-filled-tonal-button
                @click=${() =>
                  this.dispatchEvent(new CustomEvent("retry-search", { bubbles: true, composed: true }))}
              >
                重试
              </md-filled-tonal-button>
            </div>
          `
        : nothing}

      ${!this.loading && !this.loadingMore && !this.error && this.hits.length === 0
        ? html`
            <div class="state-box">
              <h2>没有找到符合条件的文档</h2>
              <p>
                ${this.hasActiveFilters
                  ? "放宽筛选条件，或切换上方来源分类再试。"
                  : this.topicLabel
                    ? "当前专题与来源下暂无文档，可切换来源或专题查看。"
                    : "换个更短的词再试，或切换上方来源分类。"}
              </p>
              ${this.hasActiveFilters
                ? html`
                    <md-outlined-button
                      @click=${() =>
                        this.dispatchEvent(new CustomEvent("reset-filters", { bubbles: true, composed: true }))}
                    >
                      清除筛选
                    </md-outlined-button>
                  `
                : nothing}
            </div>
          `
        : nothing}

      ${(!this.loading || this.loadingMore) && !this.error && this.hits.length > 0
        ? html`
            ${missingFromAll.length > 0
              ? html`
                  <div class="partial-note" role="note">
                    以下结果均未包含：<strong>${missingFromAll.join("、")}</strong>
                  </div>
                `
              : nothing}
            <ul class="serp">
              ${this.hits.map((hit) => {
                const isSelected = this.selectedDocId === hit.doc_id;
                const isChecked = this.checkedIds.includes(hit.doc_id);
                const parseWarn = PARSE_STATUS_TEXT[hit.parse_status];
                const kindLabel =
                  hit.doc_type === "html" && hit.doc_kind === "general"
                    ? ""
                    : DOC_KIND_LABELS[hit.doc_kind] || hit.doc_kind;
                const deptLabel = hit.dept_type ? DEPT_TYPE_LABELS[hit.dept_type] || "" : "";
                const sectionName =
                  hit.section && hit.section !== hit.site_name
                    ? hit.section
                    : hit.parent_doc?.title && hit.parent_doc.title !== hit.site_name
                      ? hit.parent_doc.title
                      : "";
                const children = hit.child_attachments || [];
                const siteInitial = (hit.site_name || "中").slice(0, 1);
                const hitMatchedSet = new Set((hit.matched_terms || []).map((t) => t.toLowerCase()));
                const hitMissing =
                  !this.topicLabel && cleanTerms.length > 1 && Array.isArray(hit.matched_terms)
                    ? cleanTerms.filter(
                        (t) => !hitMatchedSet.has(t.toLowerCase()) && !missingFromAllSet.has(t.toLowerCase()),
                      )
                    : [];
                const deadline = hit.deadlines && hit.deadlines.length > 0 ? describeDeadline(hit.deadlines[0]) : null;

                return html`
                  <li
                    class="serp-item ${isSelected ? "selected" : ""}"
                    @click=${(e: Event) => this.handleRowClick(e, hit)}
                  >
                    <div class="item-top">
                      <div class="item-main">
                        <div class="breadcrumb">
                          <span class="source-crumb">
                            ${this.selectMode
                              ? html`
                                  <span class="check-wrap">
                                    <md-checkbox
                                      aria-label=${`勾选《${hit.title}》`}
                                      ?checked=${isChecked}
                                      @change=${() =>
                                        this.dispatchEvent(
                                          new CustomEvent("toggle-checked", {
                                            detail: { docId: hit.doc_id },
                                            bubbles: true,
                                            composed: true,
                                          }),
                                        )}
                                    ></md-checkbox>
                                  </span>
                                `
                              : html`<span class="site-avatar" aria-hidden="true">${siteInitial}</span>`}
                            ${hit.site_id
                              ? html`
                                  <button
                                    type="button"
                                    class="site-filter-btn"
                                    title=${`只看 ${hit.site_name}`}
                                    @click=${() =>
                                      this.dispatchEvent(
                                        new CustomEvent("filter-site", {
                                          detail: { siteId: hit.site_id },
                                          bubbles: true,
                                          composed: true,
                                        }),
                                      )}
                                  >
                                    ${hit.site_name}
                                  </button>
                                `
                              : html`<span class="site-name">${hit.site_name}</span>`}
                            ${sectionName ? html`<span>› ${sectionName}</span>` : nothing}
                          </span>
                          ${deptLabel
                            ? html`
                                <button
                                  type="button"
                                  class="dept-filter-btn"
                                  title=${`只看${deptLabel}`}
                                  @click=${() =>
                                    this.dispatchEvent(
                                      new CustomEvent("filter-dept-type", {
                                        detail: { deptType: hit.dept_type },
                                        bubbles: true,
                                        composed: true,
                                      }),
                                    )}
                                >
                                  ${deptLabel}
                                </button>
                              `
                            : nothing}
                          <span>${formatDocType(hit.doc_type)}</span>
                          ${kindLabel ? html`<span>${kindLabel}</span>` : nothing}
                          <span>${hit.published_at ? `发布于 ${hit.published_at}` : "日期未注明"}</span>
                          ${parseWarn ? html`<span>${parseWarn}</span>` : nothing}
                          ${hitMissing.length > 0
                            ? html`<span class="missing-tag">缺少：${hitMissing.join("、")}</span>`
                            : nothing}
                        </div>

                        <div class="title-line">
                          <button
                            type="button"
                            class="title-btn"
                            aria-label=${hit.title}
                            @click=${() => this.openHit(hit)}
                          >
                            ${renderHighlighted(hit.title, this.terms)}
                          </button>
                          ${hit.has_deadline
                            ? html`<span class="signal-tag deadline" title="正文中包含明确报名或截止时间">报</span>`
                            : nothing}
                          ${hit.has_form
                            ? html`<span class="signal-tag form" title="包含或本身为可下载申请表">表</span>`
                            : nothing}
                          ${hit.newer_version
                            ? html`
                                <button
                                  type="button"
                                  class="newer-btn"
                                  @click=${() => this.openDocId(hit.newer_version!.doc_id, "text")}
                                >
                                  有 ${hit.newer_version.doc_year || "更新"} 新版
                                </button>
                              `
                            : nothing}
                        </div>

                        ${deadline
                          ? html`
                              <p class="deadline-row ${deadline.kind}" title=${hit.deadlines?.[0] || ""}>
                                <span class="clock">${iconClock()}</span>
                                <span class="deadline-text">${deadline.label}</span>
                              </p>
                            `
                          : nothing}
                        ${hit.access_note
                          ? html`<p class="access-note">${hit.access_note}</p>`
                          : nothing}

                        ${hit.snippet
                          ? html`<p class="snippet">${renderHighlighted(cleanSnippet(hit.snippet), this.terms)}</p>`
                          : nothing}

                        ${children.length > 0
                          ? html`
                              <div class="attachments" role="group" aria-label="页面附带文件">
                                ${children.slice(0, 3).map(
                                  (att) => html`
                                    <div class="att-chip">
                                      ${iconAttach()}
                                      <button
                                        type="button"
                                        class="att-btn"
                                        title=${att.title}
                                        @click=${() =>
                                          this.openDocId(
                                            att.doc_id,
                                            att.has_local_file && PREVIEWABLE_TYPES.has(att.doc_type) ? "pdf" : "text",
                                          )}
                                      >
                                        ${att.title}
                                      </button>
                                      <span class="att-ext">${formatDocType(att.doc_type)}</span>
                                      ${att.has_local_file
                                        ? html`
                                            <a
                                              class="att-dl"
                                              href=${`/api/files/${att.doc_id}?download=1`}
                                              title=${`下载 ${att.title}`}
                                              aria-label=${`下载 ${att.title}`}
                                            >
                                              ${iconDownload()}
                                            </a>
                                          `
                                        : nothing}
                                    </div>
                                  `,
                                )}
                                ${children.length > 3
                                  ? html`
                                      <button
                                        type="button"
                                        class="att-chip link-btn"
                                        @click=${() =>
                                          this.dispatchEvent(
                                            new CustomEvent("select-doc", {
                                              detail: { doc: hit, preferredTab: "relations" },
                                              bubbles: true,
                                              composed: true,
                                            }),
                                          )}
                                      >
                                        +${children.length - 3} 份文件
                                      </button>
                                    `
                                  : nothing}
                              </div>
                            `
                          : nothing}
                      </div>

                      ${hit.file_download_url
                        ? html`
                            <md-text-button
                              class="dl-action"
                              href=${hit.file_download_url}
                              title=${`下载 ${hit.title}`}
                            >
                              <span class="dl-icon">${iconDownload()}</span>
                              <span>下载</span>
                            </md-text-button>
                          `
                        : nothing}
                    </div>
                  </li>
                `;
              })}
            </ul>
            ${this.loadingMore
              ? html`<md-linear-progress indeterminate aria-label="正在加载更多结果"></md-linear-progress>`
              : nothing}
            ${this.loadMoreError
              ? html`<div class="load-more" role="alert"><span>继续加载失败：${this.loadMoreError}</span></div>`
              : nothing}
            ${this.canLoadMore
              ? html`
                  <div class="load-more">
                    <md-outlined-button
                      ?disabled=${this.loadingMore}
                      @click=${() =>
                        this.dispatchEvent(new CustomEvent("load-more", { bubbles: true, composed: true }))}
                    >
                      ${this.loadingMore ? "正在加载" : "加载更多"}
                    </md-outlined-button>
                  </div>
                `
              : this.loadMoreNote
                ? html`<div class="load-more">${this.loadMoreNote}</div>`
                : nothing}
          `
        : nothing}
    `;
  }
}
