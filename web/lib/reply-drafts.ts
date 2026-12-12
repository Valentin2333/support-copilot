/**
 * Unsent reply edits are kept in sessionStorage per ticket (DESIGN 15.3), so a reload does not
 * lose them. They hold customer-facing text, so signing out and the sign-in page clear them.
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

/**
 * Clears this tab's reply drafts, if there is a browser tab. Runs on sign-out and when the
 * sign-in page loads, so an ended session never leaves one operator's unsent edit for the
 * next person who signs in in the same tab.
 */
export function clearReplyDraftsInThisTab(): void {
  if (typeof window === "undefined") return;
  try {
    clearReplyDrafts(window.sessionStorage);
  } catch {
    // Storage can be unavailable (privacy settings); there is then nothing to clear.
  }
}
