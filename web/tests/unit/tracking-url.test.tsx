import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { OrderSection } from "@/components/ticket/order-section";
import { type OrderSnapshot, orderSnapshot } from "@/lib/schemas";
import { isWebUrl } from "@/lib/url";
import approved from "../fixtures/ticket-approved.json";

describe("isWebUrl", () => {
  it.each([
    ["https://tracking.example.com/x", true],
    ["HTTP://tracking.example.com/x", true],
    ["javascript:alert(1)", false],
    ["JaVaScRiPt:alert(1)", false],
    [" javascript:alert(1)", false],
    ["data:text/html,<b>x</b>", false],
    ["//evil.example/x", false],
    ["/relative/path", false],
    ["https://", false],
    ["", false],
    [null, false],
  ])("%j is %s", (value, expected) => {
    expect(isWebUrl(value)).toBe(expected);
  });
});

function renderWithTrackingUrl(url: string) {
  const order: OrderSnapshot = orderSnapshot.parse(approved.order_snapshot);
  const shipment = order.fulfillments[0];
  if (!shipment) throw new Error("the fixture needs a shipment");
  const withUrl = { ...order, fulfillments: [{ ...shipment, tracking_url: url }] };
  return renderToStaticMarkup(
    <OrderSection
      order={withUrl}
      snapshotPresent
      lookup={null}
      orderNumber={String(order.order_number ?? "")}
      deliveryOverdue={false}
    />,
  );
}

describe("tracking page link", () => {
  it("links an https tracking URL", () => {
    const html = renderWithTrackingUrl("https://tracking.example.com/dhl/1");
    expect(html).toContain('href="https://tracking.example.com/dhl/1"');
    expect(html).toContain("Track the parcel");
  });

  it("shows any other scheme as plain text, never as a link", () => {
    const html = renderWithTrackingUrl("javascript:alert(document.cookie)");
    expect(html).not.toContain("href=");
    expect(html).not.toContain("Track the parcel");
    expect(html).toContain("javascript:alert(document.cookie)");
  });
});
