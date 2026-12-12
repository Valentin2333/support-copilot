/**
 * Unsent reply edits are kept in sessionStorage per ticket (DESIGN 15.3), so a reload does not
 * lose them. They hold customer-facing text, so signing out clears them all.
 */
const PREFIX = "support-copilot:reply-draft:";

export const replyDraftKey = (ticketId: string) => `${PREFIX}${ticketId}`;

export function clearReplyDrafts(storage: Pick<Storage, "length" | "key" | "removeItem">): void {
  const keys: string[] = [];
  for (let index = 0; index < storage.length; index++) {
    const key = storage.key(index);
    if (key?.startsWith(PREFIX)) keys.push(key);
  }
  for (const key of keys) storage.removeItem(key);
}
