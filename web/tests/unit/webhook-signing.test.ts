import { describe, expect, it } from "vitest";
import { signedHeaders, signingString, signRequest, TEST_FORM_PATH } from "@/lib/webhook-signing";

// Vectors computed with the API's own signer (api/app/intake/signing.py) for the same
// secret, timestamp, method, path and body; the body includes non-ASCII text and a JSON
// newline escape, so byte-level differences would show.
const SECRET = "test-only-webhook-key-0123456789abcdef";
const TS = 1765450800;
const BODY =
  '{"message_id":"test-form-0001@support-copilot.local","from_email":"aoife.byrne@example.com","from_name":"Aoife Byrne","subject":"Chipped mug — order #1047","text":"Hello,\\none mug arrived chipped. Café ☕","source":"test_form"}';

describe("webhook signing", () => {
  it("matches the Python signer byte for byte", async () => {
    expect(await signRequest(SECRET, TS, "post", "/webhooks/email", BODY)).toBe(
      "v1=b68098e41452f6b49f1865165e8fc7cadcc91fa8f24f9c496a988b5236f510cc",
    );
  });

  it("matches the Python signer for an empty body", async () => {
    expect(await signRequest(SECRET, TS, "POST", "/webhooks/email", "")).toBe(
      "v1=72a0247720b9215c030568a24970671605e039ad35212bf80edcd3433b048f0e",
    );
  });

  it("binds the method and the path", async () => {
    const email = await signRequest(SECRET, TS, "POST", "/webhooks/email", BODY);
    expect(await signRequest(SECRET, TS, "POST", TEST_FORM_PATH, BODY)).not.toBe(email);
    expect(signingString(TS, "post", TEST_FORM_PATH, "{}")).toBe(
      `v1:${TS}:POST:/webhooks/test-form:{}`,
    );
  });

  it("builds both headers", async () => {
    const headers = await signedHeaders(SECRET, "POST", TEST_FORM_PATH, "{}", TS);
    expect(headers["X-Copilot-Timestamp"]).toBe(String(TS));
    expect(headers["X-Copilot-Signature"]).toMatch(/^v1=[0-9a-f]{64}$/);
  });
});
