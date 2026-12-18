import { normalizeReading, type ReaderDocument } from "./readerUtils";

// V1 groups adjacent matches and prefers longer phrases. Number marks in
// reading order so navigation and the footer always refer to rendered hits.
export function renderReading(doc: ReaderDocument, raw: boolean, query: string, active: number) {
  const terms = query.split(/[\s"“”]+/u).filter(Boolean)
    .sort((a, b) => b.length - a.length).slice(0, 8)
    .map(term => term.replace(/[.*+?^$()|[\]{}\\]/g, "\\$&"));
  const pattern = terms.length ? new RegExp("((?:" + terms.join("|") + ")+)", "giu") : null;
  let count = 0;

  function highlight(text: string) {
    if (!pattern) return text;
    return text.split(pattern).map((part, i) => {
      if (i % 2 === 0) return part;
      const index = count++;
      return <mark key={i} data-reader-hit={index} aria-current={active === index ? "true" : undefined}>{part}</mark>;
    });
  }

  const blocks = raw ? [] : normalizeReading(doc);
  const content = raw || !blocks.length ? (
    <article className="reader-raw">{highlight(doc.body)}</article>
  ) : (
    <article className="reader-article">
      {blocks.map((block, i) => {
        switch (block.kind) {
          case "table":
            return (
              <div key={i} className="reader-table-wrap" role="region" aria-label="正文表格" tabIndex={0}>
                <table><tbody>
                  {block.rows.map((row, r) => (
                    <tr key={r}>{row.map((cell, c) => <td key={c}>{highlight(cell)}</td>)}</tr>
                  ))}
                </tbody></table>
              </div>
            );
          case "fields":
            return <div key={i} className="reader-fields">
              {block.items.map((field, j) => <span key={j}>{highlight(field)}</span>)}
            </div>;
          case "heading":
            return <h3 key={i}>{highlight(block.text)}</h3>;
          default:
            return <p key={i} className={"reader-" + block.kind}>{highlight(block.text)}</p>;
        }
      })}
    </article>
  );
  return { content, count };
}

export function CitedText({ body, label, range }: {
  body: string;
  label: string;
  range: { start: number; end: number };
}) {
  return (
    <article className="reader-raw">
      {body.slice(0, range.start)}
      <mark className="reader-highlight" data-active-highlight="true" data-label={label} tabIndex={-1}>
        {body.slice(range.start, range.end)}
      </mark>
      {body.slice(range.end)}
    </article>
  );
}
