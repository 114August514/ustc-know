import { LitElement, css, html, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { MdFilterChip } from "@material/web/chips/filter-chip.js";
import type { MdTabs } from "@material/web/tabs/tabs.js";
import "@material/web/button/text-button.js";
import "@material/web/chips/chip-set.js";
import "@material/web/chips/filter-chip.js";
import "@material/web/tabs/primary-tab.js";
import "@material/web/tabs/tabs.js";
import { DEPT_TYPE_LABELS, DOC_KIND_LABELS, FEED_TOPIC_OPTIONS } from "../api";
import { iconChevronLeft, iconChevronRight, iconTune } from "../lib/icons";
import { DEPT_TYPE_ORDER } from "../lib/view-model";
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
      padding: 0 12px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    @media (min-width: 1024px) {
      .bar-inner {
        margin: 0 0 0 max(0px, calc((100vw - 1280px) / 2));
        width: min(100%, 1280px);
        padding-left: 166px;
        padding-right: 24px;
      }
    }
    .tabs-scroller {
      position: relative;
      flex: 1;
      min-width: 0;
      display: flex;
      align-items: center;
    }
    .tabs-wrap {
      flex: 1;
      min-width: 0;
      overflow-x: auto;
      scrollbar-width: none;
    }
    .tabs-fade {
      position: absolute;
      top: 0;
      width: 24px;
      height: 100%;
      pointer-events: none;
    }
    .tabs-fade.right {
      right: 34px;
      background: linear-gradient(90deg, transparent, var(--md-sys-color-surface));
    }
    .tabs-fade.left {
      left: 34px;
      background: linear-gradient(270deg, transparent, var(--md-sys-color-surface));
    }
    .tabs-more {
      flex-shrink: 0;
      width: 32px;
      height: 32px;
      border: none;
      border-radius: var(--md-sys-shape-corner-full);
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-primary);
      display: inline-flex;
      align-items: center;
      justify-content: center;
      cursor: pointer;
    }
    @media (pointer: coarse) {
      .tabs-more {
        width: 36px;
        height: 36px;
      }
      .tabs-fade.right {
        right: 38px;
      }
      .tabs-fade.left {
        left: 38px;
      }
    }
    .tabs-more:hover {
      background: var(--md-sys-color-surface-container-high);
    }
    .tabs-more:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
    }
    .tabs-wrap::-webkit-scrollbar {
      display: none;
    }
    md-tabs {
      --md-primary-tab-container-color: transparent;
      --md-primary-tab-container-height: 44px;
      --md-primary-tab-label-text-size: var(--md-sys-typescale-label-large-size);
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
      padding: 10px 12px;
    }
    .tools-inner {
      max-width: 1280px;
      margin: 0 auto;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px 14px;
    }
    @media (min-width: 1024px) {
      .tools-drawer {
        padding: 10px 0;
      }
      .tools-inner {
        margin: 0 0 0 max(0px, calc((100vw - 1280px) / 2));
        width: min(100%, 1280px);
        padding-left: 180px;
        padding-right: 24px;
      }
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
      font-size: var(--md-sys-typescale-body-medium-size);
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
      font-size: var(--md-sys-typescale-label-medium-size);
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
  @property({ type: Boolean }) docOpen = false;

  @state() private toolsOpen = false;
  @state() private tabsCanScrollLeft = false;
  @state() private tabsCanScrollRight = false;

  private tabsResize?: ResizeObserver;
  private tabHintFrame = 0;

  disconnectedCallback(): void {
    super.disconnectedCallback();
    this.tabsResize?.disconnect();
    if (this.tabHintFrame) cancelAnimationFrame(this.tabHintFrame);
  }

  firstUpdated(): void {
    const wrap = this.renderRoot.querySelector(".tabs-wrap");
    if (wrap instanceof HTMLElement) {
      this.tabsResize = new ResizeObserver(() => this.scheduleTabHint());
      this.tabsResize.observe(wrap);
    }
    this.scheduleTabHint();
  }

  updated(changed: Map<string, unknown>): void {
    if (changed.has("docOpen") && this.docOpen && this.toolsOpen) this.toolsOpen = false;
    this.scheduleTabHint();
  }

  private scheduleTabHint(): void {
    if (this.tabHintFrame) return;
    this.tabHintFrame = requestAnimationFrame(() => {
      this.tabHintFrame = 0;
      this.updateTabHint();
    });
  }

  private updateTabHint(): void {
    const wrap = this.renderRoot.querySelector(".tabs-wrap");
    if (!(wrap instanceof HTMLElement)) return;
    const canLeft = wrap.scrollLeft > 4;
    const canRight = wrap.scrollLeft + wrap.clientWidth < wrap.scrollWidth - 4;
    if (canLeft !== this.tabsCanScrollLeft) this.tabsCanScrollLeft = canLeft;
    if (canRight !== this.tabsCanScrollRight) this.tabsCanScrollRight = canRight;
  }

  private scrollTabsBy(delta: number): void {
    const wrap = this.renderRoot.querySelector(".tabs-wrap");
    if (wrap instanceof HTMLElement) wrap.scrollBy({ left: delta, behavior: "smooth" });
  }

  private get isSearchMode(): boolean {
    return Boolean(this.activeQuery && !this.activeTopic);
  }

  private groupedSources(): Array<{ key: string; label: string; sites: SourceItem[] }> {
    const activeDept = this.filters.dept_type;
    const buckets = new Map<string, SourceItem[]>();
    for (const source of this.sources) {
      const key = source.dept_type || "admin";
      if (activeDept && key !== activeDept && source.site_id !== this.filters.site_id) continue;
      const list = buckets.get(key) ?? [];
      list.push(source);
      buckets.set(key, list);
    }
    const ordered = [
      ...DEPT_TYPE_ORDER.filter((key) => buckets.has(key)),
      ...[...buckets.keys()].filter((key) => !(DEPT_TYPE_ORDER as readonly string[]).includes(key)),
    ];
    return ordered.map((key) => ({
      key,
      label: DEPT_TYPE_LABELS[key] || key,
      sites: (buckets.get(key) ?? []).toSorted((a, b) => a.site_name.localeCompare(b.site_name, "zh-CN")),
    }));
  }

  private getTabEntries(): Array<{ id: string; label: string }> {
    if (this.isSearchMode) {
      return [
        { id: "", label: "全部来源" },
        ...DEPT_TYPE_ORDER.map((key) => ({ id: key, label: DEPT_TYPE_LABELS[key] || key })),
      ];
    }
    return FEED_TOPIC_OPTIONS.map((o) => ({ id: o.key, label: o.shortLabel }));
  }

  private getSelectedIndex(): number {
    const entries = this.getTabEntries();
    if (this.isSearchMode) {
      const idx = entries.findIndex((e) => e.id === (this.filters.dept_type || ""));
      return idx >= 0 ? idx : 0;
    }
    const idx = entries.findIndex((e) => e.id === this.activeTopic);
    return idx >= 0 ? idx : 0;
  }

  private handleTabChange(e: Event): void {
    const tabs = e.currentTarget as MdTabs;
    const idx = tabs.activeTabIndex;
    const entries = this.getTabEntries();
    if (idx < 0 || idx >= entries.length) return;
    const entry = entries[idx];
    if (this.isSearchMode) {
      if (entry.id === (this.filters.dept_type || "")) return;
      this.dispatchEvent(
        new CustomEvent("select-dept-type", { detail: { deptType: entry.id }, bubbles: true, composed: true }),
      );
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
    const siteGroups = this.groupedSources();

    return html`
      <div class="bar-inner">
        <div class="tabs-scroller">
          ${this.tabsCanScrollLeft
            ? html`
                <button type="button" class="tabs-more" aria-label="向左查看专题" @click=${() => this.scrollTabsBy(-160)}>
                  ${iconChevronLeft()}
                </button>
                <span class="tabs-fade left" aria-hidden="true"></span>
              `
            : nothing}
          <div class="tabs-wrap" @scroll=${this.scheduleTabHint}>
            <md-tabs
              aria-label=${this.isSearchMode ? "按信息来源分类筛选" : "专题场景切换"}
              .activeTabIndex=${selectedIndex}
              @change=${this.handleTabChange}
            >
              ${entries.map(
                (tab) => html`<md-primary-tab id=${`tab-${tab.id || "all-sources"}`}>${tab.label}</md-primary-tab>`,
              )}
            </md-tabs>
          </div>
          ${this.tabsCanScrollRight
            ? html`
                <span class="tabs-fade right" aria-hidden="true"></span>
                <button type="button" class="tabs-more" aria-label="向右查看更多专题" @click=${() => this.scrollTabsBy(160)}>
                  ${iconChevronRight()}
                </button>
              `
            : nothing}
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
                  ${!this.isSearchMode
                    ? html`
                        <select
                          aria-label="按信息来源分类筛选"
                          .value=${this.filters.dept_type}
                          @change=${(e: Event) =>
                            this.dispatchEvent(
                              new CustomEvent("select-dept-type", {
                                detail: { deptType: (e.target as HTMLSelectElement).value },
                                bubbles: true,
                                composed: true,
                              }),
                            )}
                        >
                          <option value="" ?selected=${this.filters.dept_type === ""}>全部来源分类</option>
                          ${DEPT_TYPE_ORDER.map(
                            (key) =>
                              html`<option value=${key} ?selected=${this.filters.dept_type === key}>
                                ${DEPT_TYPE_LABELS[key] || key}
                              </option>`,
                          )}
                        </select>
                      `
                    : nothing}

                  <select
                    aria-label="按院系或部门筛选"
                    .value=${this.filters.site_id}
                    @change=${(e: Event) => this.emitFilter("site_id", (e.target as HTMLSelectElement).value)}
                  >
                    <option value="" ?selected=${this.filters.site_id === ""}>
                      ${this.filters.dept_type
                        ? `全部${DEPT_TYPE_LABELS[this.filters.dept_type] || "来源"}`
                        : "全部院系与部门"}
                    </option>
                    ${siteGroups.map(
                      (group) => html`
                        <optgroup label=${`${group.label}（${group.sites.length}）`}>
                          ${group.sites.map(
                            (site) =>
                              html`<option value=${site.site_id} ?selected=${this.filters.site_id === site.site_id}>
                                ${site.site_name}（${site.total_docs}）
                              </option>`,
                          )}
                        </optgroup>
                      `,
                    )}
                  </select>
                  <md-text-button
                    @click=${() =>
                      this.dispatchEvent(new CustomEvent("open-sources", { bubbles: true, composed: true }))}
                  >
                    查找站点
                  </md-text-button>

                  <select
                    aria-label="按文档类别筛选"
                    .value=${this.filters.doc_kind}
                    @change=${(e: Event) => this.emitFilter("doc_kind", (e.target as HTMLSelectElement).value)}
                  >
                    <option value="" ?selected=${this.filters.doc_kind === ""}>全部类别</option>
                    ${Object.entries(DOC_KIND_LABELS)
                      .filter(([k]) => k !== "general")
                      .map(
                        ([k, label]) =>
                          html`<option value=${k} ?selected=${this.filters.doc_kind === k}>${label}</option>`,
                      )}
                  </select>

                  <select
                    aria-label="按文件格式筛选"
                    .value=${this.filters.doc_type}
                    @change=${(e: Event) => this.emitFilter("doc_type", (e.target as HTMLSelectElement).value)}
                  >
                    <option value="" ?selected=${this.filters.doc_type === ""}>全部格式</option>
                    <option value="pdf" ?selected=${this.filters.doc_type === "pdf"}>PDF 文件</option>
                    <option value="docx,doc" ?selected=${this.filters.doc_type === "docx,doc"}>Word 文档</option>
                    <option value="xlsx,xls" ?selected=${this.filters.doc_type === "xlsx,xls"}>Excel 表格</option>
                    <option value="html" ?selected=${this.filters.doc_type === "html"}>校内网页</option>
                  </select>

                  <input
                    type="number"
                    min="2000"
                    max="2035"
                    placeholder="年份 2026"
                    aria-label="按发布年份筛选"
                    .value=${this.filters.year}
                    @change=${(e: Event) => {
                      const raw = (e.target as HTMLInputElement).value.trim();
                      if (!raw || (/^\d{4}$/.test(raw) && Number(raw) >= 2000 && Number(raw) <= 2035)) {
                        this.emitFilter("year", raw);
                      } else {
                        (e.target as HTMLInputElement).value = this.filters.year;
                      }
                    }}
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
