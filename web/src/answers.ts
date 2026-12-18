import { askDocument, askSelection, readDocument, type Context } from "./api"
import { bodySha256, citationRange, type ReaderDocument } from "./readerUtils"

export type Scope = { doc: ReaderDocument; sha: string } | { ids: string[] }
type Reply = Awaited<ReturnType<typeof askDocument>> | Awaited<ReturnType<typeof askSelection>>

export function validReply(reply: Reply, expectedModel?: string) {
  if (!Array.isArray(reply.evidence) || !Array.isArray(reply.claims)) return false
  if (reply.mode === "model") {
    if (!expectedModel || reply.model !== expectedModel || reply.fallback_reason) return false
  } else if (reply.mode !== "extractive" && reply.mode !== "extractive_fallback") return false
  if (reply.status === "insufficient_evidence") return !reply.claims.length
  if (reply.status !== "evidence_found" || !reply.evidence.length) return false
  if (reply.mode !== "model") return !reply.claims.length
  return (
    reply.claims.length > 0 &&
    reply.claims.every(
      (claim) =>
        typeof claim?.text === "string" &&
        claim.text.trim() &&
        Array.isArray(claim.refs) &&
        claim.refs.length > 0 &&
        claim.refs.every((ref) => Number.isInteger(ref) && ref >= 1 && ref <= reply.evidence.length),
    )
  )
}

// Authenticate the request scope in api.ts and check actual text before
// displaying a quote. This cannot verify the interpretation of that quote.
export async function answerWithSources(
  ctx: Context,
  scope: Scope,
  q: string,
  online: boolean,
  signal: AbortSignal,
) {
  signal.throwIfAborted()
  const reply =
    "doc" in scope
      ? await askDocument(ctx, scope.doc.document_id, q, signal, online)
      : await askSelection(ctx, scope.ids, q, signal, online)
  signal.throwIfAborted()
  if (!validReply(reply, online ? ctx.model : undefined)) return null
  const titles = new Map<string, string>()
  const ids = [...new Set(reply.evidence.map((e) => e.document_id))]
  const verified = await Promise.all(
    ids.map(async (id) => {
      const doc = "doc" in scope ? scope.doc : await readDocument(ctx, id, signal)
      const sha = "sha" in scope ? scope.sha : await bodySha256(doc.body)
      titles.set(id, doc.title)
      return reply.evidence.every((e) => e.document_id !== id || citationRange(doc, sha, e) !== null)
    }),
  )
  signal.throwIfAborted()
  return verified.every(Boolean) ? { reply, titles } : null
}
