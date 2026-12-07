import { LitElement, css, html, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { MdFilterChip } from "@material/web/chips/filter-chip.js";
import type { MdTabs } from "@material/web/tabs/tabs.js";
import "@material/web/button/text-button.js";
import "@material/web/chips/chip-set.js";
import "@material/web/chips/filter-chip.js";
import "@material/web/menu/menu.js";
import "@material/web/menu/menu-item.js";
import "@material/web/tabs/primary-tab.js";
import "@material/web/tabs/tabs.js";
import { DEPT_TYPE_LABELS, DOC_KIND_LABELS } from "../api";
import { iconChevronLeft, iconChevronRight, iconTune } from "../lib/icons";
import { DEPT_TYPE_ORDER } from "../lib/view-model";
import type { CorpusStats, SearchFilters, SourceItem } from "../types";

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
    .menu-wrap {
      position: relative;
      display: inline-flex;
    }
    .filter-trigger,
    .year-input {
      min-height: 34px;
      line-height: 1.35;
      border-radius: var(--md-sys-shape-corner-small);
      border: 1px solid var(--md-sys-color-outline-variant);
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-on-surface);
      font-size: var(--md-sys-typescale-body-medium-size);
      transition:
        border-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard),
        background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    .filter-trigger {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      padding: 6px 12px;
      max-width: 220px;
      cursor: pointer;
    }
    .filter-trigger:hover {
      background: var(--md-sys-color-surface-container-high);
    }
    .filter-trigger.active {
      background: var(--md-sys-color-primary-container);
      border-color: transparent;
      color: var(--md-sys-color-on-primary-container);
      font-weight: 500;
    }
    .trigger-label {
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
    }
    .trigger-caret {
      flex-shrink: 0;
      font-size: var(--md-sys-typescale-label-medium-size);
      color: var(--md-sys-color-on-surface-variant);
    }
    .filter-trigger.active .trigger-caret {
      color: inherit;
    }
    .year-input {
      width: 112px;
      padding: 6px 12px;
      font-variant-numeric: tabular-nums;
    }
    .filter-trigger:focus-visible,
    .year-input:focus-visible {
      outline: none;
      border-color: var(--md-sys-color-primary);
      box-shadow: inset 0 0 0 1px var(--md-sys-color-primary);
    }
    md-menu {
      --md-menu-container-color: var(--md-sys-color-surface);
      --md-menu-container-shape: var(--md-sys-shape-corner-medium);
      --md-menu-item-selected-container-color: var(--md-sys-color-primary-container);
      --md-menu-item-selected-label-text-color: var(--md-sys-color-on-primary-container);
      --md-menu-item-one-line-container-height: 40px;
      --md-menu-item-label-text-size: var(--md-sys-typescale-body-medium-size);
      min-width: 140px;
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

  @property({ type: Object }) filters!: SearchFilters;
  @property({ type: Object }) stats: CorpusStats | null = null;
  @property({ type: Array }) sources: SourceItem[] = [];
  @property({ type: Number }) activeFilterCount = 0;
  @property({ type: Boolean }) docOpen = false;

  @state() private toolsOpen = false;
  @state() private openMenu: "kind" | "type" | null = null;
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
    if (changed.has("docOpen") && this.docOpen && this.toolsOpen) {
      this.toolsOpen = false;
      this.openMenu = null;
    }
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

  private selectedSiteLabel(): string {
    if (this.filters.site_id) {
      return this.sources.find((s) => s.site_id === this.filters.site_id)?.site_name || this.filters.site_id;
    }
    return this.filters.dept_type ? `全部${DEPT_TYPE_LABELS[this.filters.dept_type] || "来源"}` : "全部院系与部门";
  }

  private selectedDocTypeLabel(): string {
    switch (this.filters.doc_type) {
      case "pdf":
        return "PDF 文件";
      case "docx,doc":
        return "Word 文档";
      case "xlsx,xls":
        return "Excel 表格";
      case "html":
        return "校内网页";
      default:
        return "全部格式";
    }
  }

  private getTabEntries(): Array<{ id: string; label: string }> {
    return [
      { id: "", label: "全部" },
      ...DEPT_TYPE_ORDER.map((key) => ({ id: key, label: DEPT_TYPE_LABELS[key] || key })),
    ];
  }

  private getSelectedIndex(): number {
    const entries = this.getTabEntries();
    const idx = entries.findIndex((e) => e.id === (this.filters.dept_type || ""));
    return idx >= 0 ? idx : 0;
  }

  private handleTabChange(e: Event): void {
    const tabs = e.currentTarget as MdTabs;
    const idx = tabs.activeTabIndex;
    const entries = this.getTabEntries();
    if (idx < 0 || idx >= entries.length) return;
    const entry = entries[idx];
    if (entry.id === (this.filters.dept_type || "")) return;
    this.dispatchEvent(
      new CustomEvent("select-dept-type", { detail: { deptType: entry.id }, bubbles: true, composed: true }),
    );
  }

  private emitFilter<K extends keyof SearchFilters>(key: K, value: SearchFilters[K]): void {
    this.dispatchEvent(
      new CustomEvent("update-filter", { detail: { key, value }, bubbles: true, composed: true }),
    );
  }

  private handleChipClick(e: Event, key: "attachments_only"): void {
    const chip = e.currentTarget as MdFilterChip;
    this.emitFilter(key, chip.selected);
  }

  render() {
    const entries = this.getTabEntries();
    const selectedIndex = this.getSelectedIndex();
    const docTypeOptions = [
      { value: "", label: "全部格式" },
      { value: "pdf", label: "PDF 文件" },
      { value: "docx,doc", label: "Word 文档" },
      { value: "xlsx,xls", label: "Excel 表格" },
      { value: "html", label: "校内网页" },
    ];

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
              aria-label="按信息来源分类筛选"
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
                  <button
                    type="button"
                    class="filter-trigger ${this.filters.site_id ? "active" : ""}"
                    aria-label="按院系或部门筛选"
                    aria-haspopup="dialog"
                    @click=${() => {
                      this.openMenu = null;
                      this.dispatchEvent(new CustomEvent("open-sources", { bubbles: true, composed: true }));
                    }}
                  >
                    <span class="trigger-label">${this.selectedSiteLabel()}</span>
                    <span class="trigger-caret" aria-hidden="true">▾</span>
                  </button>

                  <div class="menu-wrap">
                    <button
                      id="kind-menu-anchor"
                      type="button"
                      class="filter-trigger ${this.filters.doc_kind ? "active" : ""}"
                      aria-label="按文档类别筛选"
                      aria-haspopup="menu"
                      aria-expanded=${String(this.openMenu === "kind")}
                      @click=${() => {
                        this.openMenu = this.openMenu === "kind" ? null : "kind";
                      }}
                    >
                      <span class="trigger-label">
                        ${this.filters.doc_kind ? DOC_KIND_LABELS[this.filters.doc_kind] || this.filters.doc_kind : "全部类别"}
                      </span>
                      <span class="trigger-caret" aria-hidden="true">▾</span>
                    </button>
                    <md-menu
                      anchor="kind-menu-anchor"
                      positioning="popover"
                      ?open=${this.openMenu === "kind"}
                      @closed=${() => {
                        if (this.openMenu === "kind") this.openMenu = null;
                      }}
                    >
                      <md-menu-item
                        ?selected=${this.filters.doc_kind === ""}
                        @click=${() => {
                          this.openMenu = null;
                          this.emitFilter("doc_kind", "");
                        }}
                      >
                        <div slot="headline">全部类别</div>
                      </md-menu-item>
                      ${Object.entries(DOC_KIND_LABELS)
                        .filter(([k]) => k !== "general")
                        .map(
                          ([k, label]) => html`
                            <md-menu-item
                              ?selected=${this.filters.doc_kind === k}
                              @click=${() => {
                                this.openMenu = null;
                                this.emitFilter("doc_kind", k);
                              }}
                            >
                              <div slot="headline">${label}</div>
                            </md-menu-item>
                          `,
                        )}
                    </md-menu>
                  </div>

                  <div class="menu-wrap">
                    <button
                      id="type-menu-anchor"
                      type="button"
                      class="filter-trigger ${this.filters.doc_type ? "active" : ""}"
                      aria-label="按文件格式筛选"
                      aria-haspopup="menu"
                      aria-expanded=${String(this.openMenu === "type")}
                      @click=${() => {
                        this.openMenu = this.openMenu === "type" ? null : "type";
                      }}
                    >
                      <span class="trigger-label">${this.selectedDocTypeLabel()}</span>
                      <span class="trigger-caret" aria-hidden="true">▾</span>
                    </button>
                    <md-menu
                      anchor="type-menu-anchor"
                      positioning="popover"
                      ?open=${this.openMenu === "type"}
                      @closed=${() => {
                        if (this.openMenu === "type") this.openMenu = null;
                      }}
                    >
                      ${docTypeOptions.map(
                        (opt) => html`
                          <md-menu-item
                            ?selected=${this.filters.doc_type === opt.value}
                            @click=${() => {
                              this.openMenu = null;
                              this.emitFilter("doc_type", opt.value);
                            }}
                          >
                            <div slot="headline">${opt.label}</div>
                          </md-menu-item>
                        `,
                      )}
                    </md-menu>
                  </div>

                  <input
                    class="year-input"
                    type="text"
                    inputmode="numeric"
                    maxlength="4"
                    pattern="[0-9]{4}"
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
