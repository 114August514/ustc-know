import { LitElement, css, html, nothing } from "lit";
import { customElement, property, query, state } from "lit/decorators.js";
import type { MdDialog } from "@material/web/dialog/dialog.js";
import type { MdTabs } from "@material/web/tabs/tabs.js";
import "@material/web/button/outlined-button.js";
import "@material/web/dialog/dialog.js";
import "@material/web/iconbutton/icon-button.js";
import "@material/web/tabs/primary-tab.js";
import "@material/web/tabs/tabs.js";
import { DEPT_TYPE_LABELS } from "../api";
import { iconClose, iconOpenInNew } from "../lib/icons";
import { CAMPUS_SYSTEM_GROUPS, DEPT_TYPE_ORDER, formatSnapshotDate } from "../lib/view-model";
import type { BackendMode, CorpusStats, HealthStatus, SourceItem } from "../types";

@customElement("ustc-sources-dialog")
export class UstcSourcesDialog extends LitElement {
  static styles = css`
    *,
    *::before,
    *::after {
      box-sizing: border-box;
    }
    md-dialog {
      --md-dialog-container-color: var(--md-sys-color-surface);
      max-width: 760px;
      width: min(94vw, 760px);
    }
    .dialog-headline {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
      width: 100%;
    }
    .dialog-title {
      margin: 0;
      font-size: var(--md-sys-typescale-title-large-size);
      font-weight: 600;
      line-height: 1.35;
    }
    .close-icon {
      flex-shrink: 0;
      --md-icon-button-icon-size: 20px;
      color: var(--md-sys-color-on-surface-variant);
    }
    .content-wrap {
      display: grid;
      gap: 12px;
      padding-top: 4px;
      min-width: 0;
    }
    .tabs-scroll {
      overflow-x: auto;
      max-width: 100%;
      border-bottom: 1px solid var(--md-sys-color-outline-variant);
      scrollbar-width: none;
    }
    .tabs-scroll::-webkit-scrollbar {
      display: none;
    }
    md-tabs {
      --md-primary-tab-container-color: transparent;
      --md-primary-tab-active-label-text-color: var(--md-sys-color-primary);
      --md-primary-tab-inactive-label-text-color: var(--md-sys-color-on-surface-variant);
      --md-primary-tab-active-indicator-color: var(--md-sys-color-primary);
      --md-divider-thickness: 0px;
      --md-divider-color: transparent;
      min-width: max-content;
    }
    .dept-chips {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
      max-width: 100%;
    }
    .dept-chip {
      flex: 0 0 auto;
      min-height: 30px;
      border: 1px solid var(--md-sys-color-outline-variant);
      border-radius: var(--md-sys-shape-corner-full);
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-on-surface-variant);
      padding: 4px 12px;
      font-size: var(--md-sys-typescale-label-medium-size);
      cursor: pointer;
    }
    .dept-chip[aria-pressed="true"] {
      background: var(--md-sys-color-primary-container);
      color: var(--md-sys-color-on-primary-container);
      border-color: transparent;
    }
    .dept-chip:focus-visible,
    .filter-clear:focus-visible,
    .text-action:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
    }
    select:focus-visible {
      outline: none;
      border-color: var(--md-sys-color-primary);
      box-shadow: inset 0 0 0 1px var(--md-sys-color-primary);
    }
    .filter-wrap {
      position: relative;
      display: flex;
      align-items: center;
    }
    .filter-input {
      width: 100%;
      min-height: 38px;
      line-height: 1.35;
      border-radius: var(--md-sys-shape-corner-full);
      border: 1px solid var(--md-sys-color-outline-variant);
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-on-surface);
      padding: 6px 38px 6px 14px;
      font-size: var(--md-sys-typescale-body-medium-size);
    }
    .filter-input::-webkit-search-cancel-button {
      -webkit-appearance: none;
      appearance: none;
    }
    .filter-input:focus-visible {
      background: var(--md-sys-color-surface);
      border-color: var(--md-sys-color-primary);
      box-shadow: inset 0 0 0 1px var(--md-sys-color-primary);
      outline: none;
    }
    .filter-clear {
      position: absolute;
      right: 6px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      width: 28px;
      height: 28px;
      border: none;
      border-radius: var(--md-sys-shape-corner-full);
      background: transparent;
      color: var(--md-sys-color-on-surface-variant);
      cursor: pointer;
    }
    .filter-clear:hover {
      background: var(--md-sys-color-surface-container-high);
      color: var(--md-sys-color-on-surface);
    }
    .source-list,
    .system-groups {
      display: grid;
      gap: 10px;
      min-width: 0;
    }
    .source-row {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px 12px;
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface-container-low);
      padding: 10px 12px;
      min-width: 0;
    }
    .system-card {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface-container-low);
      padding: 10px 12px;
      min-width: 0;
      text-decoration: none;
      color: var(--md-sys-color-on-surface);
      transition: background-color var(--md-sys-motion-duration-short2) var(--md-sys-motion-easing-standard);
    }
    .system-card:hover {
      background: var(--md-sys-color-surface-container-high);
    }
    .system-card:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
    }
    .system-open-icon {
      display: inline-flex;
      flex-shrink: 0;
      color: var(--md-sys-color-primary);
    }
    .source-main,
    .system-main {
      min-width: 0;
      flex: 1 1 auto;
    }
    .source-main strong,
    .system-main strong {
      overflow-wrap: anywhere;
    }
    .meta {
      display: inline-flex;
      flex-wrap: wrap;
      gap: 4px 10px;
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
      font-variant-numeric: tabular-nums;
    }
    .source-actions {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }
    .text-action {
      min-height: 30px;
      border: none;
      border-radius: var(--md-sys-shape-corner-full);
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-primary);
      padding: 5px 12px;
      font-size: var(--md-sys-typescale-label-medium-size);
      font-weight: 600;
      text-decoration: none;
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 4px;
    }
    @media (pointer: coarse) {
      .dept-chip,
      .text-action {
        min-height: 36px;
      }
    }
    .text-action:hover {
      background: var(--md-sys-color-surface-container-high);
    }
    .group-label {
      margin: 2px 0 8px;
      font-size: var(--md-sys-typescale-title-small-size);
      font-weight: 600;
      color: var(--md-sys-color-on-surface-variant);
    }
    .system-list {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
      gap: 8px;
    }
    .empty-sources {
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface-container-low);
      padding: 20px 16px;
      text-align: center;
      display: grid;
      gap: 10px;
      justify-items: center;
      font-size: var(--md-sys-typescale-body-medium-size);
      color: var(--md-sys-color-on-surface-variant);
    }
    .status-grid {
      display: grid;
      gap: 10px;
      font-size: var(--md-sys-typescale-body-medium-size);
    }
    .status-card {
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface-container-low);
      padding: 12px 14px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 12px;
    }
    select {
      min-height: 36px;
      line-height: 1.35;
      border-radius: var(--md-sys-shape-corner-small);
      border: 1px solid var(--md-sys-color-outline-variant);
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-on-surface);
      padding: 6px 12px;
      font-size: var(--md-sys-typescale-body-medium-size);
      max-width: 100%;
      cursor: pointer;
    }
    @media (max-width: 560px) {
      .status-card.stack-mobile {
        flex-direction: column;
        align-items: stretch;
        gap: 8px;
      }
      .status-card.stack-mobile select {
        width: 100%;
      }
    }
  `;

  @property({ type: Boolean }) open = false;
  @property({ type: Boolean }) showDebug = false;
  @property({ type: String }) initialTab: "systems" | "sources" | "advanced" = "systems";
  @property({ type: String }) initialDeptFilter = "";
  @property({ type: Object }) health: HealthStatus | null = null;
  @property({ type: Object }) stats: CorpusStats | null = null;
  @property({ type: Array }) sources: SourceItem[] = [];
  @property({ type: String }) backendMode: BackendMode = "auto";

  @state() private tab: "systems" | "sources" | "advanced" = "systems";
  @state() private filterText = "";
  @state() private deptFilter = "";

  @query("md-dialog") private dialogEl?: MdDialog;

  protected willUpdate(changed: Map<string, unknown>): void {
    if ((changed.has("open") && this.open) || (this.open && changed.has("initialTab"))) {
      this.tab = this.initialTab === "advanced" && !this.showDebug ? "systems" : this.initialTab;
    }
    if (changed.has("open") && this.open) {
      this.deptFilter = this.initialTab === "sources" ? this.initialDeptFilter : "";
    }
    if (changed.has("showDebug") && !this.showDebug && this.tab === "advanced") {
      this.tab = "systems";
    }
  }

  protected updated(changed: Map<string, unknown>): void {
    if (this.open && (changed.has("open") || changed.has("showDebug") || changed.has("initialTab"))) {
      requestAnimationFrame(() => {
        const tabs = this.renderRoot.querySelector("md-tabs") as MdTabs | null;
        if (tabs && tabs.activeTabIndex !== this.selectedTabIndex) {
          tabs.activeTabIndex = this.selectedTabIndex;
        }
      });
    }
  }

  private requestClose(): void {
    if (this.dialogEl && typeof this.dialogEl.close === "function") {
      void this.dialogEl.close();
    } else {
      this.emitClose();
    }
  }

  private emitClose(): void {
    this.dispatchEvent(new CustomEvent("close-dialog", { bubbles: true, composed: true }));
  }

  private selectSite(siteId: string): void {
    this.dispatchEvent(
      new CustomEvent("select-site", {
        detail: { siteId },
        bubbles: true,
        composed: true,
      }),
    );
    this.requestClose();
  }

  private get selectedTabIndex(): number {
    if (this.tab === "sources") return 1;
    if (this.tab === "advanced" && this.showDebug) return 2;
    return 0;
  }

  render() {
    const q = this.filterText.trim().toLowerCase();
    const snapshot = formatSnapshotDate(this.stats?.built_at);
    const sorted = this.sources.toSorted((a, b) => b.total_docs - a.total_docs || a.site_name.localeCompare(b.site_name, "zh-CN"));
    const visible = sorted.filter((source) => {
      if (this.deptFilter && source.dept_type !== this.deptFilter) return false;
      if (!q) return true;
      return (
        source.site_name.toLowerCase().includes(q) ||
        source.site_id.toLowerCase().includes(q) ||
        (DEPT_TYPE_LABELS[source.dept_type] || "").toLowerCase().includes(q)
      );
    });
    const deptOptions = [
      { id: "", label: "全部" },
      ...DEPT_TYPE_ORDER.map((id) => ({ id, label: DEPT_TYPE_LABELS[id] || id })),
    ];

    return html`
      <md-dialog aria-labelledby="sources-dialog-title" ?open=${this.open} @closed=${this.emitClose}>
        <div slot="headline" class="dialog-headline">
          <h2 id="sources-dialog-title" class="dialog-title">
            ${this.tab === "advanced" ? "系统与引擎状态" : "校内系统与收录官网"}
          </h2>
          <md-icon-button class="close-icon" aria-label="关闭弹窗" @click=${this.requestClose}>
            ${iconClose()}
          </md-icon-button>
        </div>
        <div slot="content" class="content-wrap">
          <div class="tabs-scroll">
            <md-tabs
              .activeTabIndex=${this.selectedTabIndex}
              @change=${(e: Event) => {
                const idx = (e.currentTarget as MdTabs).activeTabIndex;
                this.tab = idx === 1 ? "sources" : idx === 2 && this.showDebug ? "advanced" : "systems";
              }}
            >
              <md-primary-tab>常用系统</md-primary-tab>
              <md-primary-tab>${this.sources.length > 0 ? `收录官网（${this.sources.length}）` : "收录官网"}</md-primary-tab>
              ${this.showDebug ? html`<md-primary-tab>引擎状态</md-primary-tab>` : nothing}
            </md-tabs>
          </div>

          ${this.tab === "sources"
            ? html`
                <div class="dept-chips" role="group" aria-label="按机构类型筛选">
                  ${deptOptions.map(
                    (option) => html`
                      <button
                        type="button"
                        class="dept-chip"
                        aria-pressed=${String(this.deptFilter === option.id)}
                        @click=${() => {
                          this.deptFilter = option.id;
                        }}
                      >
                        ${option.label}
                      </button>
                    `,
                  )}
                </div>
                <div class="filter-wrap">
                  <input
                    class="filter-input"
                    type="search"
                    placeholder="搜索学院、部门或站点名称"
                    aria-label="筛选收录站点"
                    .value=${this.filterText}
                    @input=${(e: Event) => {
                      this.filterText = (e.target as HTMLInputElement).value;
                    }}
                  />
                  ${this.filterText
                    ? html`
                        <button
                          type="button"
                          class="filter-clear"
                          aria-label="清空站点筛选"
                          @click=${() => {
                            this.filterText = "";
                          }}
                        >
                          ${iconClose()}
                        </button>
                      `
                    : nothing}
                </div>
                ${visible.length > 0
                  ? html`
                      <div class="source-list">
                        ${visible.map((source) => {
                          const homepage = source.seed_urls.find((url) => url.trim().length > 0) || "";
                          return html`
                            <div class="source-row">
                              <div class="source-main">
                                <div><strong>${source.site_name}</strong></div>
                                <div class="meta">
                                  <span>${DEPT_TYPE_LABELS[source.dept_type] || source.dept_type}</span>
                                  <span>${source.total_docs.toLocaleString()} 篇</span>
                                </div>
                              </div>
                              <div class="source-actions">
                                <button type="button" class="text-action" @click=${() => this.selectSite(source.site_id)}>
                                  站内筛选
                                </button>
                                ${homepage
                                  ? html`
                                      <a class="text-action" href=${homepage} target="_blank" rel="noreferrer">
                                        官网 ${iconOpenInNew()}
                                      </a>
                                    `
                                  : nothing}
                              </div>
                            </div>
                          `;
                        })}
                      </div>
                    `
                  : html`
                      <div class="empty-sources">
                        <span>
                          ${this.sources.length === 0
                            ? "暂未获取到校内站点目录，请检查后端服务状态。"
                            : "没有匹配的校内站点。"}
                        </span>
                        ${this.filterText || this.deptFilter
                          ? html`
                              <md-outlined-button
                                @click=${() => {
                                  this.filterText = "";
                                  this.deptFilter = "";
                                }}
                              >
                                清空筛选
                              </md-outlined-button>
                            `
                          : nothing}
                      </div>
                    `}
              `
            : this.tab === "systems"
              ? html`
                  <div class="system-groups">
                    ${CAMPUS_SYSTEM_GROUPS.map(
                      (group) => html`
                        <section>
                          <h3 class="group-label">${group.label}</h3>
                          <div class="system-list">
                            ${group.links.map(
                              (link) => html`
                                <a class="system-card" href=${link.url} target="_blank" rel="noreferrer">
                                  <div class="system-main">
                                    <div><strong>${link.name}</strong></div>
                                    <div class="meta"><span>${link.detail}</span></div>
                                  </div>
                                  <span class="system-open-icon" aria-hidden="true">${iconOpenInNew()}</span>
                                </a>
                              `,
                            )}
                          </div>
                        </section>
                      `,
                    )}
                  </div>
                `
              : html`
                  <div class="status-grid">
                    <div class="status-card">
                      <span>当前活跃引擎</span>
                      <strong>${this.health?.active_backend || "-"}</strong>
                    </div>
                    <div class="status-card">
                      <span>总文档数</span>
                      <span class="meta">${this.stats ? this.stats.doc_count.toLocaleString() : "-"}</span>
                    </div>
                    <div class="status-card">
                      <span>数据快照</span>
                      <span class="meta">${snapshot || "未提供"}</span>
                    </div>
                    <div class="status-card">
                      <span>USTC 词元计划接口</span>
                      <span>${this.health?.llm_configured ? "已配置" : "未配置（使用本地抽取）"}</span>
                    </div>
                    <div class="status-card stack-mobile">
                      <span>指定查询后端</span>
                      <select
                        aria-label="选择后端引擎"
                        .value=${this.backendMode}
                        @change=${(e: Event) =>
                          this.dispatchEvent(
                            new CustomEvent("change-backend", {
                              detail: { mode: (e.target as HTMLSelectElement).value as BackendMode },
                              bubbles: true,
                              composed: true,
                            }),
                          )}
                      >
                        <option value="auto" ?selected=${this.backendMode === "auto"}>自动（HBase 优先 / 离线 SQLite）</option>
                        <option value="sqlite" ?selected=${this.backendMode === "sqlite"}>仅 SQLite FTS5 本地库</option>
                        <option value="hbase" ?selected=${this.backendMode === "hbase"}>强制 HBase 集群网关</option>
                      </select>
                    </div>
                    ${this.stats?.run_id ? html`<div class="meta">索引批次：${this.stats.run_id}</div>` : nothing}
                  </div>
                `}
        </div>
      </md-dialog>
    `;
  }
}
