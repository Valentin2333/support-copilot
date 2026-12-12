/**
 * A cited chunk's source path (DESIGN 18, D-52). The API's `heading` is the full path from the
 * document's H1, joined with " > " (api/app/rag/chunking.py), so its first segment usually
 * repeats `doc_title`: that one is dropped. Segments are joined with " › "; ">" is never shown.
 */
export function citationPath(docTitle: string, heading: string): string {
  const segments = heading
    .split(">")
    .map((segment) => segment.trim())
    .filter(Boolean);
  if (segments[0] === docTitle.trim()) segments.shift();
  return [docTitle, ...segments].join(" › ");
}
