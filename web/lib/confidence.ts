/** Confidence bands for reading speed (DESIGN 17); UI only, the API decides nothing by them. */
export type Band = "high" | "medium" | "low";

export const LOW_BAND_BELOW = 0.6;

export function confidenceBand(confidence: number, threshold: number): Band {
  if (confidence >= threshold) return "high";
  if (confidence >= LOW_BAND_BELOW) return "medium";
  return "low";
}

export const BAND_LABEL: Record<Band, string> = { high: "High", medium: "Medium", low: "Low" };

export function toPercent(value: number): number {
  return Math.round(value * 100);
}
