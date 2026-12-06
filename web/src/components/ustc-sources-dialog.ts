import { LitElement, css, html, nothing } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import type { MdTabs } from "@material/web/tabs/tabs.js";
import "@material/web/button/text-button.js";
import "@material/web/dialog/dialog.js";
import "@material/web/tabs/primary-tab.js";
import "@material/web/tabs/tabs.js";
import { DEPT_TYPE_LABELS } from "../api";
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
      --md-primary-tab-active-indicator-color: var(--md-sys-color-primary);
    }
    .filter-input {
      width: 100%;
      height: 38px;
      border-radius: var(--md-sys-shape-corner-full);
      border: 1px solid var(--md-sys-color-outline-variant);
      background: var(--md-sys-color-surface-container-low);
      color: var(--md-sys-color-on-surface);
      padding: 0 14px;
      font-size: 0.875rem;
      outline: none;
      transition:
        background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard),
        border-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    .filter-input:focus {
      background: var(--md-sys-color-surface);
      border-color: var(--md-sys-color-primary);
    }
    .source-list {
      max-height: 340px;
      overflow-y: auto;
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
      height: 34px;
      border-radius: var(--md-sys-shape-corner-small);
      border: 1px solid var(--md-sys-color-outline-variant);
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-on-surface);
      padding: 0 10px;
      font-size: 0.8125rem;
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
        <div slot="headline">收录范围与检索底座（${this.sources.length || 26} 个校内官网）</div>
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
                <input
                  class="filter-input"
                  type="search"
                  placeholder="搜索学院、职能部门或站点代号…"
                  aria-label="筛选收录站点"
                  .value=${this.filterText}
                  @input=${(e: Event) => {
                    this.filterText = (e.target as HTMLInputElement).value;
                  }}
                />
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
                            <span>${s.site_id}</span>
                          </div>
                        </div>
                        <span class="meta">${s.total_docs.toLocaleString()} 篇</span>
                      </button>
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
                    <span>总文档数 / 词项数</span>
                    <span class="meta">
                      ${this.stats ? `${this.stats.doc_count.toLocaleString()} / ${this.stats.term_count.toLocaleString()}` : "-"}
                    </span>
                  </div>
                  <div class="status-card">
                    <span>USTC 词元计划接口</span>
                    <span>${this.health?.llm_configured ? "已配置" : "未配置（使用本地抽取）"}</span>
                  </div>
                  <div class="status-card">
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
                      <option value="auto">自动（HBase 优先，离线降级 SQLite）</option>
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
