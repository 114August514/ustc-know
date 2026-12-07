import { LitElement, css, html, nothing, type TemplateResult } from "lit";
import { customElement, property, state } from "lit/decorators.js";
import "@material/web/button/filled-tonal-button.js";
import "@material/web/button/outlined-button.js";
import "@material/web/button/text-button.js";
import "@material/web/iconbutton/icon-button.js";
import "@material/web/progress/linear-progress.js";
import { formatDocType } from "../api";
import { describeDeadline, formatUserError } from "../lib/view-model";
import { iconClock, iconClose, iconDownload, iconSparkle } from "../lib/icons";
import type { SynthesisCitation, SynthesisResponse } from "../types";

@customElement("ustc-overview-card")
export class UstcOverviewCard extends LitElement {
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
    section {
      background: var(--md-sys-color-surface-container);
      border-radius: var(--md-sys-shape-corner-extra-large);
      padding: 18px 20px;
      color: var(--md-sys-color-on-surface);
    }
    .header {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px 12px;
      margin-bottom: 12px;
    }
    .title-group {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
      min-width: 0;
    }
    .sparkle {
      display: inline-flex;
      color: var(--md-sys-color-primary);
    }
    h2 {
      margin: 0;
      font-size: var(--md-sys-typescale-title-medium-size);
      font-weight: 600;
      color: var(--md-sys-color-on-surface);
    }
    .meta {
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
      font-variant-numeric: tabular-nums;
    }
    .cit-meta {
      display: inline-flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 4px 10px;
      font-size: var(--md-sys-typescale-body-small-size);
      color: var(--md-sys-color-on-surface-variant);
      font-variant-numeric: tabular-nums;
    }
    .actions {
      display: flex;
      align-items: center;
      gap: 4px;
    }
    md-linear-progress {
      --md-linear-progress-active-indicator-color: var(--md-sys-color-primary);
      --md-linear-progress-track-color: var(--md-sys-color-surface-container-highest);
      width: 100%;
      margin: 8px 0 12px;
    }
    .shimmer-group {
      display: grid;
      gap: 8px;
      padding: 4px 0;
    }
    .shimmer {
      height: 12px;
      border-radius: var(--md-sys-shape-corner-extra-small);
      background: var(--md-sys-color-surface-container-highest);
    }
    .shimmer.w85 { width: 85%; }
    .shimmer.w70 { width: 70%; }
    .shimmer.w55 { width: 55%; }
    .notice {
      border-radius: var(--md-sys-shape-corner-medium);
      background: var(--md-sys-color-surface);
      padding: 10px 12px;
      font-size: var(--md-sys-typescale-body-medium-size);
      color: var(--md-sys-color-on-surface-variant);
      margin-bottom: 10px;
    }
    .notice.error {
      background: var(--md-sys-color-error-container);
      color: var(--md-sys-color-on-error-container);
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px 12px;
    }
    ol.citations {
      list-style: none;
      margin: 0;
      padding: 0;
      display: grid;
      gap: 12px;
    }
    .cit-head {
      display: flex;
      align-items: flex-start;
      gap: 10px;
    }
    .cit-num {
      flex-shrink: 0;
      min-width: 28px;
      height: 28px;
      padding: 0 8px;
      border-radius: var(--md-sys-shape-corner-full);
      border: none;
      cursor: pointer;
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-primary);
      font-size: var(--md-sys-typescale-label-medium-size);
      font-weight: 600;
      font-variant-numeric: tabular-nums;
      transition:
        background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard),
        color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    .cit-num:hover,
    .cit-num.active {
      background: var(--md-sys-color-primary);
      color: var(--md-sys-color-on-primary);
    }
    .cit-title-wrap {
      flex: 1;
      min-width: 0;
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 2px 10px;
    }
    .cit-title {
      background: none;
      border: none;
      padding: 0;
      margin: 0;
      text-align: left;
      font-size: var(--md-sys-typescale-body-medium-size);
      font-weight: 500;
      line-height: 1.45;
      color: var(--md-sys-color-on-surface);
      cursor: pointer;
    }
    .cit-title:hover {
      color: var(--md-sys-color-primary);
      text-decoration: underline;
    }
    .cit-quote {
      margin: 6px 0 0 38px;
      padding-left: 12px;
      border-left: 2px solid var(--md-sys-color-primary-container);
      font-family: var(--ustc-font-serif);
      font-size: var(--md-sys-typescale-body-medium-size);
      line-height: 1.75;
      color: var(--md-sys-color-on-surface);
    }
    .expand-row {
      margin-top: 12px;
      display: flex;
      justify-content: center;
    }
    .llm-blocks {
      display: grid;
      gap: 8px;
      font-size: var(--md-sys-typescale-body-medium-size);
      line-height: 1.75;
    }
    .llm-blocks ul {
      margin: 0;
      padding-left: 20px;
      display: grid;
      gap: 6px;
    }
    .llm-blocks p {
      margin: 0;
    }
    .inline-cit {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 24px;
      height: 24px;
      margin: 0 2px;
      padding: 0 6px;
      border: none;
      border-radius: var(--md-sys-shape-corner-full);
      cursor: pointer;
      vertical-align: baseline;
      font-size: var(--md-sys-typescale-label-medium-size);
      font-weight: 600;
      font-variant-numeric: tabular-nums;
      background: var(--md-sys-color-surface);
      color: var(--md-sys-color-primary);
      transition:
        background-color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard),
        color var(--md-sys-motion-duration-short3) var(--md-sys-motion-easing-standard);
    }
    .inline-cit.active,
    .inline-cit:hover {
      background: var(--md-sys-color-primary);
      color: var(--md-sys-color-on-primary);
    }
    details.clues-details {
      margin-top: 12px;
      padding-top: 10px;
      border-top: 1px solid var(--md-sys-color-outline-variant);
    }
    summary.clues-summary {
      cursor: pointer;
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: var(--md-sys-typescale-label-large-size);
      font-weight: 500;
      color: var(--md-sys-color-primary);
      list-style: none;
      min-height: 28px;
    }
    summary.clues-summary::-webkit-details-marker {
      display: none;
    }
    .clues {
      margin-top: 10px;
      display: grid;
      gap: 10px;
      font-size: var(--md-sys-typescale-body-medium-size);
    }
    .clue-heading {
      display: flex;
      align-items: center;
      gap: 6px;
      font-weight: 600;
      color: var(--md-sys-color-on-surface);
      margin-bottom: 4px;
    }
    .clue-list {
      margin: 0;
      padding-left: 18px;
      display: grid;
      gap: 4px;
      color: var(--md-sys-color-on-surface-variant);
    }
    .link-btn {
      background: none;
      border: none;
      padding: 0;
      cursor: pointer;
      color: var(--md-sys-color-primary);
      font-size: inherit;
      font-weight: 500;
    }
    .link-btn:hover {
      text-decoration: underline;
    }
    .form-pills {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }
    .form-pill {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      max-width: 100%;
      background: var(--md-sys-color-surface);
      border-radius: var(--md-sys-shape-corner-small);
      padding: 5px 10px;
    }
    .form-title {
      max-width: 240px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      text-align: left;
    }
    .dl-link {
      display: inline-flex;
      align-items: center;
      justify-content: center;
      min-width: 28px;
      min-height: 28px;
      color: var(--md-sys-color-on-surface-variant);
      text-decoration: none;
    }
    @media (pointer: coarse) {
      .cit-num,
      .dl-link {
        min-width: 36px;
        min-height: 36px;
      }
      summary.clues-summary {
        min-height: 36px;
      }
    }
    .dl-link:hover {
      color: var(--md-sys-color-primary);
    }
    .cit-num:focus-visible,
    .cit-title:focus-visible,
    .inline-cit:focus-visible,
    .link-btn:focus-visible,
    .dl-link:focus-visible {
      outline: 2px solid var(--md-sys-color-primary);
      outline-offset: 2px;
      border-radius: var(--md-sys-shape-corner-extra-small);
    }
    .clue-row {
      display: flex;
      flex-wrap: wrap;
      align-items: baseline;
      gap: 4px 8px;
    }
    .clue-source {
      max-width: 300px;
      overflow: hidden;
      text-overflow: ellipsis;
      white-space: nowrap;
      vertical-align: bottom;
    }
    .mono {
      font-family: var(--ustc-font-mono);
      color: var(--md-sys-color-on-surface);
    }
    .close-icon {
      --md-icon-button-icon-size: 18px;
      --md-icon-button-state-layer-height: 32px;
      --md-icon-button-state-layer-width: 32px;
    }
  `;

  @property({ type: Object }) data: SynthesisResponse | null = null;
  @property({ type: Boolean }) loading = false;
  @property({ type: String }) error: string | null = null;
  @property({ type: String }) heading = "要点整理";
  @property({ type: Boolean }) llmConfigured = false;
  @property({ type: Number }) activeCitationIndex: number | null = null;

  @state() private expanded = false;

  updated(changed: Map<string, unknown>): void {
    if (changed.has("data")) {
      this.expanded = false;
    }
  }

  private emitSelectCitation(cit: SynthesisCitation): void {
    this.dispatchEvent(
      new CustomEvent("select-citation", { detail: { citation: cit }, bubbles: true, composed: true }),
    );
  }

  private emitOpenDoc(docId: string, preferredTab: "text" | "pdf" | "relations" = "text"): void {
    this.dispatchEvent(
      new CustomEvent("open-doc-id", { detail: { docId, preferredTab }, bubbles: true, composed: true }),
    );
  }

  private renderInlineCitations(text: string, byIdx: Map<number, SynthesisCitation>): TemplateResult[] {
    const cleaned = text.replace(/\*\*\s*(\[\d+\])\s*\*\*/g, "$1");
    const parts = cleaned.split(/(\[\d+\])/g);
    return parts.map((part) => {
      const m = part.match(/^\[(\d+)\]$/);
      if (m) {
        const idx = Number(m[1]);
        const cit = byIdx.get(idx);
        if (cit) {
          return html`
            <button
              type="button"
              class="inline-cit ${this.activeCitationIndex === idx ? "active" : ""}"
              aria-label=${`查看引用 [${idx}]：${cit.title}`}
              title=${`${cit.title}：${cit.quote}`}
              @click=${() => this.emitSelectCitation(cit)}
            >
              ${idx}
            </button>
          `;
        }
      }
      const boldParts = part.split(/\*\*([^*]+)\*\*/g);
      return html`${boldParts.map((seg, i) => (i % 2 === 1 ? html`<strong>${seg}</strong>` : seg))}`;
    });
  }

  private renderLlmMarkdown(markdown: string, byIdx: Map<number, SynthesisCitation>): TemplateResult[] {
    const lines = markdown
      .split("\n")
      .map((l) => l.trim())
      .filter((l) => l !== "" && !l.startsWith("### "));
    const blocks: TemplateResult[] = [];
    let bullets: string[] = [];

    const flush = () => {
      if (bullets.length === 0) return;
      const items = bullets;
      blocks.push(
        html`<ul>${items.map((item) => html`<li>${this.renderInlineCitations(item, byIdx)}</li>`)}</ul>`,
      );
      bullets = [];
    };

    for (const line of lines) {
      if (line.startsWith("- ")) {
        bullets.push(line.slice(2));
        continue;
      }
      flush();
      if (line.startsWith("> ")) {
        blocks.push(html`<div class="notice">${line.slice(2)}</div>`);
      } else {
        blocks.push(html`<p>${this.renderInlineCitations(line, byIdx)}</p>`);
      }
    }
    flush();
    return blocks;
  }

  render() {
    if (!this.loading && !this.error && !this.data) return nothing;

    const byIdx = new Map<number, SynthesisCitation>();
    const seenDocIds = new Set<string>();
    const dedupedCitations: SynthesisCitation[] = [];
    if (this.data) {
      for (const c of this.data.citations) {
        byIdx.set(c.index, c);
        if (!seenDocIds.has(c.doc_id)) {
          seenDocIds.add(c.doc_id);
          dedupedCitations.push(c);
        }
      }
    }
    const visibleCitations = this.expanded ? dedupedCitations : dedupedCitations.slice(0, 2);
    const clueCount = this.data
      ? this.data.highlights.deadlines.length +
        this.data.highlights.contacts.length +
        this.data.related_forms.length +
        this.data.newer_version_alerts.length
      : 0;
    const hasClues = clueCount > 0;

    return html`
      <section aria-label=${this.heading}>
        <div class="header">
          <div class="title-group">
            <span class="sparkle">${iconSparkle()}</span>
            <h2>${this.heading}</h2>
            ${this.data
              ? html`
                  <span class="meta">
                    ${this.data.mode_used === "ustc_llm"
                      ? `AI 整理（${this.data.citations.length} 份原文）`
                      : `${dedupedCitations.length} 份原文依据`}
                  </span>
                `
              : nothing}
          </div>

          <div class="actions">
            ${this.data &&
            this.llmConfigured &&
            this.data.mode_used !== "ustc_llm" &&
            this.data.citations.length > 0
              ? html`
                  <md-filled-tonal-button
                    ?disabled=${this.loading}
                    title="仅将下方摘录原文发送至中科大词元计划接口整理"
                    @click=${() =>
                      this.dispatchEvent(new CustomEvent("retry-llm", { bubbles: true, composed: true }))}
                  >
                    AI 深度梳理
                  </md-filled-tonal-button>
                `
              : nothing}
            <md-icon-button
              class="close-icon"
              aria-label="收起要点整理"
              @click=${() => this.dispatchEvent(new CustomEvent("close-panel", { bubbles: true, composed: true }))}
            >
              ${iconClose()}
            </md-icon-button>
          </div>
        </div>

        ${this.loading
          ? html`
              <md-linear-progress indeterminate aria-label="正在整理校内依据"></md-linear-progress>
              <div class="shimmer-group" aria-hidden="true">
                <div class="shimmer w85"></div>
                <div class="shimmer w70"></div>
                <div class="shimmer w55"></div>
              </div>
            `
          : nothing}

        ${this.error
          ? html`
              <div class="notice error" role="alert">
                <span>要点整理失败：${formatUserError(this.error)}</span>
                <md-filled-tonal-button
                  @click=${() =>
                    this.dispatchEvent(new CustomEvent("retry-synthesis", { bubbles: true, composed: true }))}
                >
                  重试
                </md-filled-tonal-button>
              </div>
            `
          : nothing}

        ${!this.loading && this.data
          ? html`
              ${this.data.fallback_reason ? html`<div class="notice">${this.data.fallback_reason}</div>` : nothing}
              ${this.data.low_relevance_warning
                ? html`<div class="notice error" role="alert">${this.data.low_relevance_warning}</div>`
                : nothing}

              ${this.data.mode_used === "ustc_llm"
                ? html`<div class="llm-blocks">${this.renderLlmMarkdown(this.data.answer_markdown, byIdx)}</div>`
                : this.data.citations.length > 0
                  ? html`
                      <ol class="citations">
                        ${visibleCitations.map(
                          (cit, idx) => html`
                            <li>
                              <div class="cit-head">
                                <button
                                  type="button"
                                  class="cit-num ${this.activeCitationIndex === cit.index ? "active" : ""}"
                                  aria-label=${`查看引用 [${idx + 1}]：${cit.title}`}
                                  @click=${() => this.emitSelectCitation(cit)}
                                >
                                  ${idx + 1}
                                </button>
                                <div class="cit-title-wrap">
                                  <button
                                    type="button"
                                    class="cit-title"
                                    @click=${() => this.emitSelectCitation(cit)}
                                  >
                                    ${cit.title}
                                  </button>
                                  <span class="cit-meta">
                                    <span>${cit.site_name}</span>
                                    <span>${cit.published_at || "日期未注明"}</span>
                                  </span>
                                </div>
                              </div>
                              <p class="cit-quote">${cit.quote}</p>
                            </li>
                          `,
                        )}
                      </ol>
                      ${dedupedCitations.length > 2
                        ? html`
                            <div class="expand-row">
                              <md-outlined-button
                                aria-expanded=${String(this.expanded)}
                                @click=${() => {
                                  this.expanded = !this.expanded;
                                }}
                              >
                                ${this.expanded
                                  ? "收起引用"
                                  : `展开其余 ${dedupedCitations.length - 2} 条`}
                              </md-outlined-button>
                            </div>
                          `
                        : nothing}
                    `
                  : html`<div class="meta">当前命中文档中暂无可直接引用的正文片段，请查看下方列表。</div>`}

              ${hasClues
                ? html`
                    <details class="clues-details">
                      <summary class="clues-summary">
                        ${iconClock()}
                        <span>时间节点、申请表与新版提醒（${clueCount}）</span>
                      </summary>
                    <div class="clues">
                      ${this.data.highlights.deadlines.length > 0 ||
                      this.data.highlights.contacts.length > 0
                        ? html`
                            <div>
                              <div class="clue-heading">
                                ${iconClock()}
                                <span>关键时间与联系方式</span>
                              </div>
                              <ul class="clue-list">
                                ${this.data.highlights.deadlines.map((dl) => {
                                  const dlInfo = describeDeadline(dl.text);
                                  return html`
                                    <li>
                                      <span>${dlInfo.label}</span>
                                      <button
                                        type="button"
                                        class="link-btn"
                                        @click=${() => this.emitOpenDoc(dl.doc_id, "text")}
                                      >
                                        查看出处
                                      </button>
                                    </li>
                                  `;
                                })}
                                ${this.data.highlights.contacts.map(
                                  (ct) => html`
                                    <li>
                                      <div class="clue-row">
                                        <span class="mono">${ct.text}</span>
                                        <button
                                          type="button"
                                          class="link-btn clue-source"
                                          title=${ct.title}
                                          @click=${() => this.emitOpenDoc(ct.doc_id, "text")}
                                        >
                                          ${ct.title}
                                        </button>
                                      </div>
                                    </li>
                                  `,
                                )}
                              </ul>
                            </div>
                          `
                        : nothing}

                      ${this.data.related_forms.length > 0
                        ? html`
                            <div>
                              <div class="clue-heading">关联申请表与附件</div>
                              <div class="form-pills">
                                ${this.data.related_forms.slice(0, 5).map(
                                  (f) => html`
                                    <div class="form-pill">
                                      <button
                                        type="button"
                                        class="link-btn form-title"
                                        title=${f.title}
                                        @click=${() =>
                                          this.emitOpenDoc(
                                            f.doc_id,
                                            f.has_local_file &&
                                              ["pdf", "doc", "docx", "xls", "xlsx", "ppt", "pptx"].includes(f.doc_type)
                                              ? "pdf"
                                              : "text",
                                          )}
                                      >
                                        ${f.title}
                                      </button>
                                      <span class="meta">${formatDocType(f.doc_type)}</span>
                                      ${f.has_local_file
                                        ? html`
                                            <a
                                              class="dl-link"
                                              href=${`/api/files/${f.doc_id}?download=1`}
                                              title=${`下载 ${f.title}`}
                                              aria-label=${`下载 ${f.title}`}
                                            >
                                              ${iconDownload()}
                                            </a>
                                          `
                                        : nothing}
                                    </div>
                                  `,
                                )}
                              </div>
                            </div>
                          `
                        : nothing}

                      ${this.data.newer_version_alerts.length > 0
                        ? html`
                            <div>
                              <div class="clue-heading">版本时效提醒</div>
                              <ul class="clue-list">
                                ${this.data.newer_version_alerts.map(
                                  (al) => html`
                                    <li>
                                      <span>《${al.older_title}》已有新版：</span>
                                      <button
                                        type="button"
                                        class="link-btn"
                                        @click=${() => this.emitOpenDoc(al.newer_doc.doc_id, "text")}
                                      >
                                        ${al.newer_doc.title}（${al.newer_doc.published_at || al.newer_doc.doc_year}）
                                      </button>
                                    </li>
                                  `,
                                )}
                              </ul>
                            </div>
                          `
                        : nothing}
                    </div>
                    </details>
                  `
                : nothing}
            `
          : nothing}
      </section>
    `;
  }
}
