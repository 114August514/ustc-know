import { LitElement, css, html, nothing } from "lit";
import { customElement, property, query } from "lit/decorators.js";
import "@material/web/button/filled-button.js";
import "@material/web/iconbutton/icon-button.js";
import { iconClose, iconSearch } from "../lib/icons";

@customElement("ustc-search-box")
export class UstcSearchBox extends LitElement {
  static styles = css`
    *,
    *::before,
    *::after {
      box-sizing: border-box;
    }
    :host {
      display: block;
      width: 100%;
      max-width: 100%;
    }
    :host([hidden]) {
      display: none;
    }
    form {
      display: flex;
      align-items: center;
      gap: 6px;
      width: 100%;
      max-width: 100%;
      background: var(--md-sys-color-surface);
      border: 1px solid var(--md-sys-color-outline-variant);
      border-radius: var(--md-sys-shape-corner-full);
      padding: 4px 6px 4px 16px;
      min-height: 48px;
      transition:
        box-shadow var(--md-sys-motion-duration-short4) var(--md-sys-motion-easing-standard),
        border-color var(--md-sys-motion-duration-short4) var(--md-sys-motion-easing-standard),
        background-color var(--md-sys-motion-duration-short4) var(--md-sys-motion-easing-standard);
    }
    :host([variant="topbar"]) form {
      min-height: 44px;
      padding: 2px 6px 2px 14px;
      background: var(--md-sys-color-surface-container-low);
      border-color: transparent;
    }
    form:hover {
      box-shadow: var(--ustc-shadow-search);
    }
    form:focus-within {
      background: var(--md-sys-color-surface);
      border-color: var(--md-sys-color-primary);
      box-shadow: var(--ustc-shadow-search);
    }
    .leading {
      display: inline-flex;
      align-items: center;
      color: var(--md-sys-color-on-surface-variant);
      flex-shrink: 0;
    }
    input[type="search"] {
      flex: 1;
      min-width: 0;
      border: none;
      outline: none;
      background: transparent;
      color: var(--md-sys-color-on-surface);
      font-size: var(--md-sys-typescale-body-large-size);
      line-height: 1.5;
      padding: 6px 4px;
    }
    input[type="search"]::placeholder {
      color: var(--md-sys-color-on-surface-variant);
    }
    input[type="search"]::-webkit-search-cancel-button {
      -webkit-appearance: none;
      appearance: none;
    }
    .clear-btn,
    .topbar-submit {
      --md-icon-button-icon-size: 18px;
      --md-icon-button-state-layer-height: 34px;
      --md-icon-button-state-layer-width: 34px;
      color: var(--md-sys-color-on-surface-variant);
    }
    .topbar-submit {
      color: var(--md-sys-color-primary);
    }
    .hero-submit {
      --md-filled-button-container-height: 36px;
      --md-filled-button-label-text-size: var(--md-sys-typescale-label-large-size);
      flex-shrink: 0;
    }
  `;

  @property({ type: String, reflect: true }) variant: "hero" | "topbar" = "hero";
  @property({ type: String }) value = "";
  @property({ type: Boolean }) loading = false;
  @property({ type: String }) placeholder = "搜索通知、制度或申请表";

  @query("input") private inputEl?: HTMLInputElement;

  public focusInput(select = true): void {
    this.inputEl?.focus();
    if (select) this.inputEl?.select();
  }

  private handleInput(e: Event): void {
    const val = (e.target as HTMLInputElement).value;
    this.dispatchEvent(new CustomEvent("value-change", { detail: { value: val }, bubbles: true, composed: true }));
  }

  private handleClear(): void {
    this.dispatchEvent(new CustomEvent("value-change", { detail: { value: "" }, bubbles: true, composed: true }));
    this.focusInput(false);
  }

  private handleSubmit(e: Event): void {
    e.preventDefault();
    const val = (this.inputEl?.value ?? this.value).trim();
    if (!val) {
      this.focusInput(false);
      return;
    }
    this.dispatchEvent(new CustomEvent("search-submit", { detail: { value: val }, bubbles: true, composed: true }));
  }

  render() {
    return html`
      <form role="search" aria-label="校内文档搜索" @submit=${this.handleSubmit}>
        ${this.variant === "hero" ? html`<span class="leading">${iconSearch()}</span>` : nothing}
        <input
          type="search"
          .value=${this.value}
          placeholder=${this.placeholder}
          aria-label="搜索校内通知、制度与申请表"
          autocomplete="off"
          @input=${this.handleInput}
        />
        ${this.value
          ? html`
              <md-icon-button
                class="clear-btn"
                type="button"
                aria-label="清空搜索词"
                @click=${this.handleClear}
              >
                ${iconClose()}
              </md-icon-button>
            `
          : nothing}
        ${this.variant === "hero"
          ? html`
              <md-filled-button class="hero-submit" type="submit" ?disabled=${this.loading}>
                搜索
              </md-filled-button>
            `
          : html`
              <md-icon-button
                class="topbar-submit"
                type="submit"
                aria-label="搜索"
                ?disabled=${this.loading}
              >
                ${iconSearch()}
              </md-icon-button>
            `}
      </form>
    `;
  }
}
