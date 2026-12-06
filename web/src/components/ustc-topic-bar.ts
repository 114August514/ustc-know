import { LitElement, css, html, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { MdFilterChip } from "@material/web/chips/filter-chip.js";
import type { MdTabs } from "@material/web/tabs/tabs.js";
import "@material/web/button/text-button.js";
import "@material/web/chips/chip-set.js";
import "@material/web/chips/filter-chip.js";
import "@material/web/tabs/primary-tab.js";
import "@material/web/tabs/tabs.js";
import { DOC_KIND_LABELS, FEED_TOPIC_OPTIONS } from "../api";
import { iconTune } from "../lib/icons";
import type { CorpusStats, FeedTopic, SearchFilters, SourceItem } from "../types";

@customElement("ustc-topic-bar")
export class UstcTopicBar extends LitElement {
  static styles = css`
    *,
    *::before,
    *::after {
      box-sizing: border-box;
    }
    :host {
      display: block;
      width: 100%;
      background: var(--md-sys-color-surface);
      border-bottom: 1px solid var(--md-sys-color-outline-variant);
    }
    :host([hidden]) {
      display: none;
    }
    .bar-inner {
      max-width: 1280px;
      margin: 0 auto;
      padding: 0 16px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    .tabs-wrap {
      flex: 1;
      min-width: 0;
      overflow-x: auto;
      scrollbar-width: none;
    }
    .tabs-wrap::-webkit-scrollbar {
      display: none;
    }
    md-tabs {
      --md-primary-tab-container-color: transparent;
      --md-primary-tab-container-height: 44px;
      --md-primary-tab-label-text-size: 0.875rem;
      --md-primary-tab-active-label-text-color: var(--md-sys-color-primary);
      --md-primary-tab-inactive-label-text-color: var(--md-sys-color-on-surface-variant);
      --md-primary-tab-active-indicator-color: var(--md-sys-color-primary);
      --md-divider-thickness: 0px;
      --md-divider-color: transparent;
      display: inline-flex;
      min-width: max-content;
    }
    md-primary-tab {
      flex: 0 0 auto;
      padding-inline: 14px;
      white-space: nowrap;
    }
    .tools-btn {
      flex-shrink: 0;
      --md-text-button-label-text-color: var(--md-sys-color-on-surface-variant);
      --md-text-button-container-height: 34px;
    }
    .tools-btn.active {
      --md-text-button-label-text-color: var(--md-sys-color-primary);
    }
    .tools-drawer {
      background: var(--md-sys-color-surface-container-low);
      border-top: 1px solid var(--md-sys-color-outline-variant);
      padding: 10px 16px;
    }
    .tools-inner {
      max-width: 1280px;
      margin: 0 auto;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px 14px;
    }
    .select-group {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }
    select,
    input[type="number"] {
      min-height: 34px;
      line-height: 1.35;
      border-radius: var(--md-sys-shape-corner-small);
      border: 1px solid var(--md-sys-color-outline-variant);
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-on-surface);
      font-size: 0.8125rem;
      transition: border-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    select {
      padding: 6px 10px;
      cursor: pointer;
    }
    input[type="number"] {
      width: 96px;
      padding: 6px 10px;
      font-variant-numeric: tabular-nums;
    }
    select:focus-visible,
    input[type="number"]:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 1px;
      border-color: var(--md-sys-color-primary);
    }
    md-chip-set {
      --md-filter-chip-container-height: 32px;
      --md-filter-chip-selected-container-color: var(--md-sys-color-primary-container);
      --md-filter-chip-selected-label-text-color: var(--md-sys-color-on-primary-container);
    }
    .btn-icon {
      display: inline-flex;
      margin-right: 4px;
      vertical-align: middle;
    }
    .count-pill {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 18px;
      height: 18px;
      padding: 0 5px;
      margin-left: 5px;
      border-radius: var(--md-sys-shape-corner-full);
      background: var(--md-sys-color-primary-container);
      color: var(--md-sys-color-on-primary-container);
      font-size: 0.6875rem;
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }
  `;

  @property({ type: String }) activeQuery = "";
  @property({ type: String }) activeTopic: FeedTopic | null = null;
  @property({ type: Object }) filters!: SearchFilters;
  @property({ type: Object }) stats: CorpusStats | null = null;
  @property({ type: Array }) sources: SourceItem[] = [];
  @property({ type: Number }) activeFilterCount = 0;

  @state() private toolsOpen = false;

  private getTabEntries(): Array<{ id: string; label: string }> {
    const topicEntries = FEED_TOPIC_OPTIONS.map((o) => ({ id: o.key, label: o.shortLabel }));
    if (this.activeQuery) {
      return [{ id: "__search__", label: "搜索结果" }, ...topicEntries];
    }
    return topicEntries;
  }

  private getSelectedIndex(): number {
    const entries = this.getTabEntries();
    if (this.activeQuery && !this.activeTopic) return 0;
    const idx = entries.findIndex((e) => e.id === this.activeTopic);
    return idx >= 0 ? idx : 0;
  }

  private handleTabChange(e: Event): void {
    const tabs = e.currentTarget as MdTabs;
    const idx = tabs.activeTabIndex;
    const entries = this.getTabEntries();
    if (idx < 0 || idx >= entries.length) return;
    const entry = entries[idx];
    if (entry.id === "__search__") {
      if (this.activeQuery && this.activeTopic !== null) {
        this.dispatchEvent(new CustomEvent("return-search", { bubbles: true, composed: true }));
      }
      return;
    }
    const nextTopic = entry.id as FeedTopic;
    if (nextTopic === this.activeTopic && !this.activeQuery) return;
    this.dispatchEvent(
      new CustomEvent("select-topic", { detail: { topic: nextTopic }, bubbles: true, composed: true }),
    );
  }

  private emitFilter<K extends keyof SearchFilters>(key: K, value: SearchFilters[K]): void {
    this.dispatchEvent(
      new CustomEvent("update-filter", { detail: { key, value }, bubbles: true, composed: true }),
    );
  }

  private handleChipClick(e: Event, key: "attachments_only" | "opportunity_only" | "sort_by"): void {
    const chip = e.currentTarget as MdFilterChip;
    const nextSelected = chip.selected;
    if (key === "sort_by") {
      this.emitFilter("sort_by", nextSelected ? "newest" : "relevance");
    } else {
      this.emitFilter(key, nextSelected);
    }
  }

  render() {
    const entries = this.getTabEntries();
    const selectedIndex = this.getSelectedIndex();
    const sortedSites = this.sources.toSorted((a, b) => b.total_docs - a.total_docs);

    return html`
      <div class="bar-inner">
        <div class="tabs-wrap">
          <md-tabs
            aria-label="专题场景切换"
            .activeTabIndex=${selectedIndex}
            @change=${this.handleTabChange}
          >
            ${entries.map(
              (tab) => html`<md-primary-tab id=${`tab-${tab.id}`}>${tab.label}</md-primary-tab>`,
            )}
          </md-tabs>
        </div>

        <md-text-button
          class="tools-btn ${this.toolsOpen || this.activeFilterCount > 0 ? "active" : ""}"
          aria-expanded=${String(this.toolsOpen)}
          @click=${() => {
            this.toolsOpen = !this.toolsOpen;
          }}
        >
          <span class="btn-icon">${iconTune()}</span>
          <span>筛选工具</span>
          ${this.activeFilterCount > 0
            ? html`<span class="count-pill">${this.activeFilterCount}</span>`
            : nothing}
        </md-text-button>
      </div>

      ${this.toolsOpen
        ? html`
            <div class="tools-drawer">
              <div class="tools-inner">
                <div class="select-group">
                  <select
                    aria-label="按院系或部门筛选"
                    .value=${this.filters.site_id}
                    @change=${(e: Event) => this.emitFilter("site_id", (e.target as HTMLSelectElement).value)}
                  >
                    <option value="">全部院系与部门</option>
                    ${sortedSites.map(
                      (s) => html`<option value=${s.site_id}>${s.site_name} (${s.total_docs})</option>`,
                    )}
                  </select>

                  <select
                    aria-label="按文档类别筛选"
                    .value=${this.filters.doc_kind}
                    @change=${(e: Event) => this.emitFilter("doc_kind", (e.target as HTMLSelectElement).value)}
                  >
                    <option value="">全部类别</option>
                    ${Object.entries(DOC_KIND_LABELS)
                      .filter(([k]) => k !== "general")
                      .map(([k, label]) => html`<option value=${k}>${label}</option>`)}
                  </select>

                  <select
                    aria-label="按文件格式筛选"
                    .value=${this.filters.doc_type}
                    @change=${(e: Event) => this.emitFilter("doc_type", (e.target as HTMLSelectElement).value)}
                  >
                    <option value="">全部格式</option>
                    <option value="pdf">PDF 文件</option>
                    <option value="docx,doc">Word 文档</option>
                    <option value="xlsx,xls">Excel 表格</option>
                    <option value="html">校内网页</option>
                  </select>

                  <input
                    type="number"
                    min="2000"
                    max="2030"
                    placeholder="年份 2026"
                    aria-label="按发布年份筛选"
                    .value=${this.filters.year}
                    @change=${(e: Event) => this.emitFilter("year", (e.target as HTMLInputElement).value)}
                  />
                </div>

                <md-chip-set aria-label="快捷筛选条件">
                  <md-filter-chip
                    label="只看可下载文件"
                    ?selected=${this.filters.attachments_only}
                    @click=${(e: Event) => this.handleChipClick(e, "attachments_only")}
                  ></md-filter-chip>
                  <md-filter-chip
                    label="按发布时间排序"
                    ?selected=${this.filters.sort_by === "newest"}
                    @click=${(e: Event) => this.handleChipClick(e, "sort_by")}
                  ></md-filter-chip>
                  <md-filter-chip
                    label="聚焦学习科研"
                    ?selected=${this.filters.opportunity_only}
                    @click=${(e: Event) => this.handleChipClick(e, "opportunity_only")}
                  ></md-filter-chip>
                </md-chip-set>

                ${this.activeFilterCount > 0
                  ? html`
                      <md-text-button
                        @click=${() =>
                          this.dispatchEvent(new CustomEvent("clear-filters", { bubbles: true, composed: true }))}
                      >
                        清除筛选
                      </md-text-button>
                    `
                  : nothing}
              </div>
            </div>
          `
        : nothing}
    `;
  }
}
