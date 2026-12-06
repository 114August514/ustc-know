import { html, type TemplateResult } from "lit";

export function renderHighlighted(text: string, terms: string[]): Array<string | TemplateResult> {
  if (!text) return [];
  const cleaned = terms
    .map((t) => t.trim())
    .filter((t) => t.length > 0)
    .toSorted((a, b) => b.length - a.length)
    .slice(0, 8)
    .map((t) => t.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));

  if (cleaned.length === 0) return [text];
  const re = new RegExp(`((?:${cleaned.join("|")})+)`, "gi");
  const parts = text.split(re);
  return parts.map((part, idx) => (idx % 2 === 1 ? html`<mark>${part}</mark>` : part));
}
