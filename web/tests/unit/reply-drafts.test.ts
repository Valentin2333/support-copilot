import { describe, expect, it } from "vitest";
import { clearReplyDrafts, replyDraftKey } from "@/lib/reply-drafts";

function memoryStorage(entries: Record<string, string>) {
  const map = new Map(Object.entries(entries));
  return {
    get length() {
      return map.size;
    },
    key: (index: number) => [...map.keys()][index] ?? null,
    removeItem: (key: string) => {
      map.delete(key);
    },
    keys: () => [...map.keys()],
  };
}

describe("clearReplyDrafts", () => {
  it("removes every saved reply draft and nothing else", () => {
    const storage = memoryStorage({
      [replyDraftKey("a")]: "Hi Aoife",
      [replyDraftKey("b")]: "Hi Rachel",
      "support-copilot:orientation-dismissed": "true",
      other: "x",
    });
    clearReplyDrafts(storage);
    expect(storage.keys()).toEqual(["support-copilot:orientation-dismissed", "other"]);
  });
});
