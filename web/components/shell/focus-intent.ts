/**
 * Where focus should go after the next client navigation (DESIGN 22.2): normally the new
 * page's h1; "keep" when a ticket was opened from the queue with the mouse or j/k at
 * >= 1280 px, so the queue keeps focus and j/k keep working.
 */
type Intent = "heading" | "keep";

let intent: Intent = "heading";
let navigated = false;

export function setFocusIntent(next: Intent) {
  intent = next;
}

/** Called by page titles when they mount: whether to take focus now. */
export function consumeFocusIntent(): boolean {
  const first = !navigated;
  navigated = true;
  const current = intent;
  intent = "heading";
  return !first && current === "heading";
}
