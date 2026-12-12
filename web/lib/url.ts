/**
 * Whether a URL from order data may become a link: absolute http or https only. Anything else
 * (javascript:, data:, a relative path, a typo) is shown as plain text, because the order
 * snapshot comes from a store API we do not control.
 */
export function isWebUrl(value: string | null | undefined): value is string {
  if (!value || !/^https?:\/\//i.test(value)) return false;
  try {
    const { protocol } = new URL(value);
    return protocol === "http:" || protocol === "https:";
  } catch {
    return false;
  }
}
