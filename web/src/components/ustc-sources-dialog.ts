import { LitElement, css, html, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { MdTabs } from "@material/web/tabs/tabs.js";
import "@material/web/button/outlined-button.js";
import "@material/web/button/text-button.js";
import "@material/web/dialog/dialog.js";
import "@material/web/tabs/primary-tab.js";
import "@material/web/tabs/tabs.js";
import { DEPT_TYPE_LABELS } from "../api";
import { iconClose } from "../lib/icons";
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
      max-width: 680px;
      width: min(92vw, 680px);
    }
    .content-wrap {
      display: grid;
      gap: 12px;
      padding-top: 4px;
    }
    md-tabs {
      --md-primary-tab-container-color: transparent;
      --md-primary-tab-active-label-text-color: var(--md-sys-color-primary);
      --md-primary-tab-inactive-label-text-color: var(--md-sys-color-on-surface-variant);
      --md-primary-tab-active-indicator-color: var(--md-sys-color-primary);
      --md-divider-thickness: 0px;
      --md-divider-color: transparent;
      border-bottom: 1px solid var(--md-sys-color-outline-variant);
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
      font-size: 0.875rem;
      transition:
        background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard),
        border-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    .filter-input::-webkit-search-cancel-button {
      -webkit-appearance: none;
      appearance: none;
    }
    .filter-input:focus-visible {
      background: var(--md-sys-color-surface);
      border-color: var(--md-sys-color-primary);
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 1px;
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
    .source-list {
      display: grid;
      gap: 6px;
    }
    .source-row {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
      border: none;
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface-container-low);
      padding: 10px 14px;
      text-align: left;
      cursor: pointer;
      color: var(--md-sys-color-on-surface);
      transition:
        background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard),
        color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    .source-row:hover {
      background: var(--md-sys-color-primary-container);
      color: var(--md-sys-color-on-primary-container);
    }
    .source-row:focus-visible,
    .filter-clear:focus-visible,
    select:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
    }
    .empty-sources {
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface-container-low);
      padding: 20px 16px;
      text-align: center;
      display: grid;
      gap: 10px;
      justify-items: center;
      font-size: 0.875rem;
      color: var(--md-sys-color-on-surface-variant);
    }
    .meta {
      display: inline-flex;
      flex-wrap: wrap;
      gap: 4px 10px;
      font-size: 0.75rem;
      color: var(--md-sys-color-on-surface-variant);
      font-variant-numeric: tabular-nums;
    }
    .status-grid {
      display: grid;
      gap: 10px;
      font-size: 0.875rem;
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
      font-size: 0.8125rem;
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
  @property({ type: Object }) health: HealthStatus | null = null;
  @property({ type: Object }) stats: CorpusStats | null = null;
  @property({ type: Array }) sources: SourceItem[] = [];
  @property({ type: String }) backendMode: BackendMode = "auto";

  @state() private tab: "sources" | "advanced" = "sources";
  @state() private filterText = "";

  private emitClose(): void {
    this.dispatchEvent(new CustomEvent("close-dialog", { bubbles: true, composed: true }));
  }

  render() {
    const q = this.filterText.trim().toLowerCase();
    const sorted = this.sources.toSorted((a, b) => b.total_docs - a.total_docs);
    const visible = q
      ? sorted.filter(
          (s) =>
            s.site_name.toLowerCase().includes(q) ||
            s.site_id.toLowerCase().includes(q) ||
            (DEPT_TYPE_LABELS[s.dept_type] || "").toLowerCase().includes(q),
        )
      : sorted;

    return html`
      <md-dialog ?open=${this.open} @closed=${this.emitClose}>
        <div slot="headline">
          ${this.sources.length > 0
            ? `收录范围与检索底座（${this.sources.length} 个校内官网）`
            : "收录范围与检索底座"}
        </div>
        <div slot="content" class="content-wrap">
          <md-tabs
            .activeTabIndex=${this.tab === "sources" ? 0 : 1}
            @change=${(e: Event) => {
              const idx = (e.currentTarget as MdTabs).activeTabIndex;
              this.tab = idx === 1 ? "advanced" : "sources";
            }}
          >
            <md-primary-tab>校内站点目录</md-primary-tab>
            <md-primary-tab>引擎与后端状态</md-primary-tab>
          </md-tabs>

          ${this.tab === "sources"
            ? html`
                <div class="filter-wrap">
                  <input
                    class="filter-input"
                    type="search"
                    placeholder="搜索学院或职能部门名称…"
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
                        ${visible.map(
                          (s) => html`
                            <button
                              type="button"
                              class="source-row"
                              @click=${() => {
                                this.dispatchEvent(
                                  new CustomEvent("select-site", {
                                    detail: { siteId: s.site_id },
                                    bubbles: true,
                                    composed: true,
                                  }),
                                );
                                this.emitClose();
                              }}
                            >
                              <div>
                                <div><strong>${s.site_name}</strong></div>
                                <div class="meta">
                                  <span>${DEPT_TYPE_LABELS[s.dept_type] || s.dept_type}</span>
                                </div>
                              </div>
                              <span class="meta">${s.total_docs.toLocaleString()} 篇</span>
                            </button>
                          `,
                        )}
                      </div>
                    `
                  : html`
                      <div class="empty-sources">
                        <span>
                          ${this.sources.length === 0
                            ? "暂未获取到校内站点目录，请检查后端服务状态。"
                            : "没有匹配的校内站点。"}
                        </span>
                        ${this.filterText
                          ? html`
                              <md-outlined-button
                                @click=${() => {
                                  this.filterText = "";
                                }}
                              >
                                清空筛选
                              </md-outlined-button>
                            `
                          : nothing}
                      </div>
                    `}
              `
            : html`
                <div class="status-grid">
                  <div class="status-card">
                    <span>当前活跃引擎</span>
                    <strong>${this.health?.active_backend || "-"}</strong>
                  </div>
                  <div class="status-card">
                    <span>总文档数 / 词项数</span>
                    <span class="meta">
                      ${this.stats ? `${this.stats.doc_count.toLocaleString()} / ${this.stats.term_count.toLocaleString()}` : "-"}
                    </span>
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
                      <option value="auto">自动（HBase 优先 / 离线 SQLite）</option>
                      <option value="sqlite">仅 SQLite FTS5 本地库</option>
                      <option value="hbase">强制 HBase 集群网关</option>
                    </select>
                  </div>
                  ${this.stats?.run_id
                    ? html`<div class="meta">索引批次：${this.stats.run_id}</div>`
                    : nothing}
                </div>
              `}
        </div>
        <div slot="actions">
          <md-text-button @click=${this.emitClose}>关闭</md-text-button>
        </div>
      </md-dialog>
    `;
  }
}
