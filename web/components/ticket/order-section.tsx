import { ArrowSquareOut } from "@phosphor-icons/react/ssr";
import { linkClasses } from "@/components/ui/button";
import { CopyButton } from "@/components/ui/copy-button";
import { LocalTime } from "@/components/ui/local-time";
import { Notice } from "@/components/ui/notice";
import { formatDay, formatMoney } from "@/lib/format";
import {
  FINANCIAL_STATUS_LABEL,
  FULFILLMENT_STATUS_LABEL,
  humanize,
  SHIPMENT_STATUS_LABEL,
} from "@/lib/labels";
import { multiplyAmount } from "@/lib/money";
import type { OrderLookup, OrderSnapshot } from "@/lib/schemas";
import { isWebUrl } from "@/lib/url";
import { Section } from "./section";

/** The order the agent looked up (DESIGN 21.3 section 4), from `order_snapshot`. */
export function OrderSection({
  order,
  snapshotPresent,
  lookup,
  orderNumber,
  deliveryOverdue,
}: {
  order: OrderSnapshot | null;
  snapshotPresent: boolean;
  lookup: OrderLookup | null | undefined;
  orderNumber: string | null;
  deliveryOverdue: boolean;
}) {
  if (!order) {
    return (
      <Section title="Order" testId="order">
        <p className="text-body text-fg-secondary">
          {emptyMessage(snapshotPresent, lookup, orderNumber)}
        </p>
      </Section>
    );
  }
  return (
    <Section title={`Order ${order.name}`} testId="order">
      {lookup === "found_by_email" ? (
        <p className="text-small text-fg-tertiary">
          The email names no order number; this is the customer&rsquo;s most recent order.
        </p>
      ) : null}
      {order.cancelled_at ? (
        <Notice tone="attention" headingLevel={null}>
          Cancelled on {formatDay(order.cancelled_at.slice(0, 10))}
          {order.cancel_reason ? ` (${humanize(order.cancel_reason).toLowerCase()})` : ""}.
        </Notice>
      ) : null}
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-body">
        <Fact label="Placed">
          <LocalTime iso={order.created_at} />
        </Fact>
        <Fact label="Payment">
          {FINANCIAL_STATUS_LABEL[order.financial_status] ?? humanize(order.financial_status)}
        </Fact>
        <Fact label="Shipping">
          {order.fulfillment_status
            ? (FULFILLMENT_STATUS_LABEL[order.fulfillment_status] ??
              humanize(order.fulfillment_status))
            : "Not shipped"}
        </Fact>
        <Fact label="Total">
          <span className="tabular">{formatMoney(order.total_price, order.currency)}</span>
        </Fact>
      </dl>

      <table className="w-full text-body">
        <caption className="sr-only">Items in order {order.name}</caption>
        <thead className="sr-only">
          <tr>
            <th scope="col">Item</th>
            <th scope="col">Line total</th>
          </tr>
        </thead>
        <tbody>
          {order.line_items.map((item, index) => (
            <tr key={item.id ?? index} className="border-line border-t">
              <td className="py-2 pr-3 align-top text-fg">
                <span className="tabular">{item.quantity}</span> × {item.title}
                {item.variant_title ? `, ${item.variant_title}` : ""}
              </td>
              <td className="py-2 text-right align-top" data-testid="line-total">
                <LineTotal price={item.price} quantity={item.quantity} currency={order.currency} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {order.fulfillments.length > 0 ? (
        <div className="space-y-3">
          <h3 className="font-semibold text-body text-fg">Shipments</h3>
          {order.fulfillments.map((shipment, index) => (
            <dl key={shipment.id ?? index} className="space-y-1 text-body">
              <Fact label="Carrier">{shipment.tracking_company ?? "Not known"}</Fact>
              {shipment.tracking_number ? (
                <Fact label="Tracking number">
                  <span className="inline-flex items-center gap-1">
                    <span className="font-mono text-small wrap-anywhere">
                      {shipment.tracking_number}
                    </span>
                    <CopyButton value={shipment.tracking_number} label="Copy tracking number" />
                  </span>
                </Fact>
              ) : null}
              <Fact label="Status">
                {shipment.shipment_status
                  ? (SHIPMENT_STATUS_LABEL[shipment.shipment_status] ??
                    humanize(shipment.shipment_status))
                  : "No tracking events yet"}
              </Fact>
              {shipment.delivered_at ? (
                <Fact label="Delivered">
                  <LocalTime iso={shipment.delivered_at} />
                </Fact>
              ) : shipment.estimated_delivery_at ? (
                <Fact label="Estimated delivery">
                  {deliveryOverdue ? (
                    <span className="font-medium text-attention-fg">
                      Overdue since {formatDay(shipment.estimated_delivery_at, false)}
                    </span>
                  ) : (
                    formatDay(shipment.estimated_delivery_at)
                  )}
                </Fact>
              ) : null}
              {isWebUrl(shipment.tracking_url) ? (
                <Fact label="Tracking page">
                  <a
                    href={shipment.tracking_url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className={`${linkClasses} inline-flex items-center gap-1`}
                  >
                    Track the parcel
                    <ArrowSquareOut size={16} aria-hidden="true" />
                    <span className="sr-only">(opens in a new tab)</span>
                  </a>
                </Fact>
              ) : shipment.tracking_url ? (
                // Not an http(s) URL: shown as text, never as a link.
                <Fact label="Tracking page">
                  <span
                    data-testid="tracking-url-text"
                    className="font-mono text-small wrap-anywhere"
                  >
                    {shipment.tracking_url}
                  </span>
                </Fact>
              ) : null}
            </dl>
          ))}
        </div>
      ) : null}

      {order.refunds.length > 0 ? (
        <div className="space-y-1">
          <h3 className="font-semibold text-body text-fg">Refunds already made</h3>
          <ul className="space-y-1 text-body">
            {order.refunds.map((refund, index) => (
              <li key={refund.id ?? index} className="tabular">
                {formatMoney(refund.amount, order.currency)} on{" "}
                {formatDay(refund.created_at.slice(0, 10))}
                {refund.note ? <span className="text-fg-secondary"> ({refund.note})</span> : null}
              </li>
            ))}
          </ul>
        </div>
      ) : null}

      {order.discount_codes.length > 0 ? (
        <div className="space-y-1">
          <h3 className="font-semibold text-body text-fg">Discount codes</h3>
          <ul className="space-y-1 text-body">
            {order.discount_codes.map((code) => (
              <li key={code.code}>
                <span className="font-mono text-small">{code.code}</span>{" "}
                <span className="tabular text-fg-secondary">
                  {code.type === "percentage"
                    ? `${code.amount}%`
                    : formatMoney(code.amount, order.currency)}
                </span>
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </Section>
  );
}

function Fact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-small text-fg-secondary">{label}</dt>
      <dd className="text-fg">{children}</dd>
    </div>
  );
}

function emptyMessage(
  snapshotPresent: boolean,
  lookup: OrderLookup | null | undefined,
  orderNumber: string | null,
) {
  if (snapshotPresent) return "The order details could not be read.";
  switch (lookup) {
    case "not_found":
      return orderNumber
        ? `No order found for #${orderNumber}.`
        : "No order found for the number in the email.";
    case "email_mismatch":
      return "The order named in the email belongs to another customer, so its details are not shown.";
    case "none_for_email":
      return "No order number in the email, and no orders for this address.";
    default:
      return "No order referenced in this email.";
  }
}

/**
 * A line's money (DESIGN 21.3 item 4, D-33): the line total, and under it the unit price when
 * more than one was bought, so a price next to a quantity is never ambiguous.
 */
function LineTotal({
  price,
  quantity,
  currency,
}: {
  price: string;
  quantity: number;
  currency: string;
}) {
  const total = multiplyAmount(price, quantity);
  const each = (
    <span className="tabular text-small text-fg-secondary">
      {formatMoney(price, currency)} each
    </span>
  );
  if (total === null) return each;
  return (
    <>
      <span className="tabular block text-fg">{formatMoney(total, currency)}</span>
      {quantity > 1 ? <span className="block">{each}</span> : null}
    </>
  );
}
