/** Fired on window after a decision, retry or reprocess, so counts and the queue refresh. */
export const TICKETS_CHANGED_EVENT = "support-copilot:tickets-changed";

export function notifyTicketsChanged() {
  window.dispatchEvent(new Event(TICKETS_CHANGED_EVENT));
}
