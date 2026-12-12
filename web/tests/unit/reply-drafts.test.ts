import { afterEach, describe, expect, it, vi } from "vitest";
import { clearReplyDrafts, clearReplyDraftsInThisTab, replyDraftKey } from "@/lib/reply-drafts";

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

describe("clearReplyDraftsInThisTab (sign-out and the sign-in page)", () => {
  afterEach(() => vi.unstubAllGlobals());

  it("clears the tab's reply drafts", () => {
    const storage = memoryStorage({ [replyDraftKey("a")]: "Hi", keep: "1" });
    vi.stubGlobal("window", { sessionStorage: storage });
    clearReplyDraftsInThisTab();
    expect(storage.keys()).toEqual(["keep"]);
  });

  it("does nothing on the server or when storage is blocked", () => {
    expect(() => clearReplyDraftsInThisTab()).not.toThrow();
    vi.stubGlobal("window", {
      get sessionStorage(): Storage {
        throw new Error("SecurityError");
      },
    });
    expect(() => clearReplyDraftsInThisTab()).not.toThrow();
  });
});
