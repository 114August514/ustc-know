import { LitElement, css, html, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { MdTabs } from "@material/web/tabs/tabs.js";
import "@material/web/tabs/primary-tab.js";
import "@material/web/tabs/tabs.js";
import { DEPT_TYPE_LABELS, DOC_KIND_LABELS } from "../api";
import { iconCheck, iconChevronLeft, iconChevronRight } from "../lib/icons";
import { DEPT_TYPE_ORDER } from "../lib/view-model";
import type { CorpusStats, SearchFilters, SourceItem } from "../types";

const PRESET_YEARS = ["2026", "2025", "2024", "2023", "2022"] as const;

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
      position: relative;
      z-index: 20;
      width: 100%;
      background: var(--md-sys-color-surface);
    }
    :host([hidden]) {
      display: none;
    }
    .bar-row {
      width: 100%;
      border-bottom: 1px solid var(--md-sys-color-outline-variant);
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
    @media (min-width: 900px) {
      .bar-inner {
        margin: 0 0 0 max(0px, calc((100vw - 1280px) / 2));
        width: min(100%, 900px);
        padding-left: 148px;
        padding-right: 20px;
      }
    }
    @media (min-width: 1024px) {
      :host([docopen]) .bar-inner {
        margin: 0;
        width: 52%;
        max-width: none;
        padding-left: 8px;
        padding-right: 20px;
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
      min-width: auto;
      padding-inline: 12px;
      white-space: nowrap;
    }
    .tools-btn {
      flex-shrink: 0;
      display: inline-flex;
      align-items: center;
      gap: 4px;
      min-height: 30px;
      padding: 0 10px;
      border: 1px solid transparent;
      border-radius: var(--md-sys-shape-corner-extra-small);
      background: transparent;
      color: var(--md-sys-color-on-surface-variant);
      font-size: var(--md-sys-typescale-label-large-size);
      font-weight: 400;
      cursor: pointer;
      transition:
        background-color var(--md-sys-motion-duration-short2) var(--md-sys-motion-easing-standard),
        border-color var(--md-sys-motion-duration-short2) var(--md-sys-motion-easing-standard),
        color var(--md-sys-motion-duration-short2) var(--md-sys-motion-easing-standard);
    }
    .tools-btn:hover {
      background: var(--md-sys-color-surface-container-low);
      border-color: var(--md-sys-color-outline-variant);
      color: var(--md-sys-color-on-surface);
    }
    .tools-btn.active {
      background: var(--md-sys-color-surface-container-low);
      border-color: var(--md-sys-color-outline-variant);
      color: var(--md-sys-color-primary);
      font-weight: 500;
    }
    .tools-btn:focus-visible,
    .filter-trigger:focus-visible,
    .tool-toggle:focus-visible,
    .tool-clear:focus-visible,
    .gs-menu-item:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
    }
    .tools-drawer {
      background: var(--md-sys-color-surface);
      padding: 8px 12px 2px;
    }
    .tools-inner {
      max-width: 1280px;
      margin: 0 auto;
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 4px;
    }
    @media (min-width: 900px) {
      .tools-drawer {
        padding: 8px 0 2px;
      }
      .tools-inner {
        margin: 0 0 0 max(0px, calc((100vw - 1280px) / 2));
        width: min(100%, 900px);
        padding-left: 152px;
        padding-right: 20px;
      }
    }
    @media (min-width: 1024px) {
      :host([docopen]) .tools-inner {
        margin: 0;
        width: 52%;
        max-width: none;
        padding-left: 12px;
        padding-right: 20px;
      }
    }
    .select-group {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 4px;
    }
    .menu-wrap {
      position: relative;
      display: inline-flex;
    }
    .filter-trigger,
    .tool-toggle,
    .tool-clear {
      display: inline-flex;
      align-items: center;
      gap: 4px;
      min-height: 28px;
      padding: 2px 8px;
      border: none;
      border-radius: var(--md-sys-shape-corner-extra-small);
      background: transparent;
      color: var(--md-sys-color-on-surface-variant);
      font-size: var(--md-sys-typescale-body-medium-size);
      font-weight: 400;
      cursor: pointer;
      max-width: 220px;
      transition:
        background-color var(--md-sys-motion-duration-short2) var(--md-sys-motion-easing-standard),
        color var(--md-sys-motion-duration-short2) var(--md-sys-motion-easing-standard);
    }
    .filter-trigger:hover,
    .tool-toggle:hover,
    .tool-clear:hover {
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-on-surface);
    }
    .filter-trigger.active,
    .tool-toggle.active {
      color: var(--md-sys-color-primary);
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
      opacity: 0.72;
    }
    .gs-menu {
      position: absolute;
      top: calc(100% + 4px);
      left: 0;
      z-index: 40;
      min-width: 148px;
      margin: 0;
      padding: 4px 0;
      list-style: none;
      border-radius: var(--md-sys-shape-corner-small);
      background: var(--md-sys-color-surface);
      box-shadow: var(--ustc-shadow-menu);
      border: 1px solid var(--md-sys-color-outline-variant);
    }
    .gs-menu-item {
      width: 100%;
      min-height: 32px;
      padding: 4px 16px 4px 10px;
      border: none;
      background: transparent;
      color: var(--md-sys-color-on-surface);
      font-size: var(--md-sys-typescale-body-medium-size);
      text-align: left;
      display: flex;
      align-items: center;
      gap: 8px;
      cursor: pointer;
      white-space: nowrap;
    }
    .gs-menu-item:hover {
      background: var(--md-sys-color-surface-container-low);
    }
    .gs-menu-item[aria-checked="true"] {
      color: var(--md-sys-color-primary);
      font-weight: 500;
    }
    .gs-check {
      width: 14px;
      height: 14px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      flex-shrink: 0;
      color: var(--md-sys-color-primary);
    }
    .gs-menu-divider {
      height: 1px;
      margin: 4px 0;
      background: var(--md-sys-color-outline-variant);
    }
    .gs-year-row {
      padding: 6px 12px 4px;
      display: flex;
      align-items: center;
      gap: 6px;
    }
    .year-input {
      width: 92px;
      min-height: 28px;
      padding: 2px 8px;
      border-radius: var(--md-sys-shape-corner-extra-small);
      border: 1px solid var(--md-sys-color-outline-variant);
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-on-surface);
      font-size: var(--md-sys-typescale-body-small-size);
      font-variant-numeric: tabular-nums;
    }
    .year-input:focus-visible {
      outline: none;
      border-color: var(--md-sys-color-primary);
      box-shadow: inset 0 0 0 1px var(--md-sys-color-primary);
    }
    .count-pill {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 18px;
      height: 18px;
      padding: 0 5px;
      border-radius: var(--md-sys-shape-corner-full);
      background: var(--md-sys-color-primary-container);
      color: var(--md-sys-color-on-primary-container);
      font-size: var(--md-sys-typescale-label-medium-size);
      font-weight: 600;
      font-variant-numeric: tabular-nums;
    }
    @media (pointer: coarse) {
      .tools-btn,
      .filter-trigger,
      .tool-toggle,
      .tool-clear,
      .gs-menu-item {
        min-height: 36px;
      }
    }
  `;

  @property({ type: Object }) filters!: SearchFilters;
  @property({ type: Object }) stats: CorpusStats | null = null;
  @property({ type: Array }) sources: SourceItem[] = [];
  @property({ type: Number }) activeFilterCount = 0;
  @property({ type: Boolean, reflect: true }) docOpen = false;

  @state() private toolsOpen = false;
  @state() private openMenu: "kind" | "type" | "year" | null = null;
  @state() private tabsCanScrollLeft = false;
  @state() private tabsCanScrollRight = false;

  private tabsResize?: ResizeObserver;
  private tabHintFrame = 0;

  private onDocumentPointerDown = (e: Event): void => {
    if (!this.openMenu) return;
    if (!e.composedPath().includes(this)) {
      this.openMenu = null;
    }
  };

  private onDocumentKeyDown = (e: KeyboardEvent): void => {
    if (e.key === "Escape" && this.openMenu) {
      e.stopPropagation();
      this.openMenu = null;
    }
  };

  connectedCallback(): void {
    super.connectedCallback();
    window.addEventListener("pointerdown", this.onDocumentPointerDown);
    window.addEventListener("keydown", this.onDocumentKeyDown, true);
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    window.removeEventListener("pointerdown", this.onDocumentPointerDown);
    window.removeEventListener("keydown", this.onDocumentKeyDown, true);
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
      <div class="bar-row">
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

        <button
          type="button"
          class="tools-btn ${this.toolsOpen || this.activeFilterCount > 0 ? "active" : ""}"
          aria-expanded=${String(this.toolsOpen)}
          @click=${() => {
            this.toolsOpen = !this.toolsOpen;
            if (!this.toolsOpen) this.openMenu = null;
          }}
        >
          <span>工具</span>
          ${this.activeFilterCount > 0
            ? html`<span class="count-pill">${this.activeFilterCount}</span>`
            : nothing}
        </button>
      </div>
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
                    ${this.openMenu === "kind"
                      ? html`
                          <ul class="gs-menu" role="menu" aria-label="文档类别">
                            <li>
                              <button
                                type="button"
                                class="gs-menu-item"
                                role="menuitemradio"
                                aria-checked=${String(this.filters.doc_kind === "")}
                                @click=${() => {
                                  this.openMenu = null;
                                  this.emitFilter("doc_kind", "");
                                }}
                              >
                                <span class="gs-check" aria-hidden="true">${this.filters.doc_kind === "" ? iconCheck() : nothing}</span>
                                <span>全部类别</span>
                              </button>
                            </li>
                            ${Object.entries(DOC_KIND_LABELS)
                              .filter(([k]) => k !== "general")
                              .map(
                                ([k, label]) => html`
                                  <li>
                                    <button
                                      type="button"
                                      class="gs-menu-item"
                                      role="menuitemradio"
                                      aria-checked=${String(this.filters.doc_kind === k)}
                                      @click=${() => {
                                        this.openMenu = null;
                                        this.emitFilter("doc_kind", k);
                                      }}
                                    >
                                      <span class="gs-check" aria-hidden="true">${this.filters.doc_kind === k ? iconCheck() : nothing}</span>
                                      <span>${label}</span>
                                    </button>
                                  </li>
                                `,
                              )}
                          </ul>
                        `
                      : nothing}
                  </div>

                  <div class="menu-wrap">
                    <button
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
                    ${this.openMenu === "type"
                      ? html`
                          <ul class="gs-menu" role="menu" aria-label="文件格式">
                            ${docTypeOptions.map(
                              (opt) => html`
                                <li>
                                  <button
                                    type="button"
                                    class="gs-menu-item"
                                    role="menuitemradio"
                                    aria-checked=${String(this.filters.doc_type === opt.value)}
                                    @click=${() => {
                                      this.openMenu = null;
                                      this.emitFilter("doc_type", opt.value);
                                    }}
                                  >
                                    <span class="gs-check" aria-hidden="true">${this.filters.doc_type === opt.value ? iconCheck() : nothing}</span>
                                    <span>${opt.label}</span>
                                  </button>
                                </li>
                              `,
                            )}
                          </ul>
                        `
                      : nothing}
                  </div>

                  <div class="menu-wrap">
                    <button
                      type="button"
                      class="filter-trigger ${this.filters.year ? "active" : ""}"
                      aria-label="按发布年份筛选"
                      aria-haspopup="menu"
                      aria-expanded=${String(this.openMenu === "year")}
                      @click=${() => {
                        this.openMenu = this.openMenu === "year" ? null : "year";
                      }}
                    >
                      <span class="trigger-label">${this.filters.year ? `${this.filters.year} 年` : "不限年份"}</span>
                      <span class="trigger-caret" aria-hidden="true">▾</span>
                    </button>
                    ${this.openMenu === "year"
                      ? html`
                          <ul class="gs-menu" role="menu" aria-label="发布年份">
                            <li>
                              <button
                                type="button"
                                class="gs-menu-item"
                                role="menuitemradio"
                                aria-checked=${String(!this.filters.year)}
                                @click=${() => {
                                  this.openMenu = null;
                                  this.emitFilter("year", "");
                                }}
                              >
                                <span class="gs-check" aria-hidden="true">${!this.filters.year ? iconCheck() : nothing}</span>
                                <span>不限年份</span>
                              </button>
                            </li>
                            ${PRESET_YEARS.map(
                              (yr) => html`
                                <li>
                                  <button
                                    type="button"
                                    class="gs-menu-item"
                                    role="menuitemradio"
                                    aria-checked=${String(this.filters.year === yr)}
                                    @click=${() => {
                                      this.openMenu = null;
                                      this.emitFilter("year", yr);
                                    }}
                                  >
                                    <span class="gs-check" aria-hidden="true">${this.filters.year === yr ? iconCheck() : nothing}</span>
                                    <span>${yr} 年</span>
                                  </button>
                                </li>
                              `,
                            )}
                            <li class="gs-menu-divider" role="separator"></li>
                            <li class="gs-year-row">
                              <input
                                class="year-input"
                                type="text"
                                inputmode="numeric"
                                maxlength="4"
                                pattern="[0-9]{4}"
                                placeholder="自定义年份"
                                aria-label="输入自定义年份"
                                .value=${this.filters.year}
                                @keydown=${(e: KeyboardEvent) => {
                                  if (e.key === "Enter") {
                                    const raw = (e.target as HTMLInputElement).value.trim();
                                    if (!raw || (/^\d{4}$/.test(raw) && Number(raw) >= 2000 && Number(raw) <= 2035)) {
                                      this.openMenu = null;
                                      this.emitFilter("year", raw);
                                    }
                                  }
                                }}
                                @change=${(e: Event) => {
                                  const raw = (e.target as HTMLInputElement).value.trim();
                                  if (!raw || (/^\d{4}$/.test(raw) && Number(raw) >= 2000 && Number(raw) <= 2035)) {
                                    this.openMenu = null;
                                    this.emitFilter("year", raw);
                                  } else {
                                    (e.target as HTMLInputElement).value = this.filters.year;
                                  }
                                }}
                              />
                            </li>
                          </ul>
                        `
                      : nothing}
                  </div>
                </div>

                <button
                  type="button"
                  class="tool-toggle ${this.filters.attachments_only ? "active" : ""}"
                  aria-pressed=${String(this.filters.attachments_only)}
                  @click=${() => this.emitFilter("attachments_only", !this.filters.attachments_only)}
                >
                  ${this.filters.attachments_only ? iconCheck() : nothing}
                  <span>只看可下载文件</span>
                </button>

                ${this.activeFilterCount > 0
                  ? html`
                      <button
                        type="button"
                        class="tool-clear"
                        @click=${() => {
                          this.openMenu = null;
                          this.dispatchEvent(new CustomEvent("clear-filters", { bubbles: true, composed: true }));
                        }}
                      >
                        清除
                      </button>
                    `
                  : nothing}
              </div>
            </div>
          `
        : nothing}
    `;
  }
}
