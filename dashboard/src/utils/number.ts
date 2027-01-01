export type NumberGrouping = "cn" | "western" | "none";

/** Format a number using 4-digit Chinese, 3-digit Western, or no grouping. */
export function formatGroupedNumber(
  value: number | string | null | undefined,
  grouping: NumberGrouping = "cn",
): string {
  const numeric = Number(value || 0);
  if (!Number.isFinite(numeric)) return "0";
  const rounded = Math.round(numeric);
  const sign = rounded < 0 ? "-" : "";
  const digits = String(Math.abs(rounded));
  if (grouping === "none") return `${sign}${digits}`;
  const size = grouping === "western" ? 3 : 4;
  if (digits.length <= size) return `${sign}${digits}`;
  const groups: string[] = [];
  for (let end = digits.length; end > 0; end -= size) {
    groups.unshift(digits.slice(Math.max(0, end - size), end));
  }
  return `${sign}${groups.join(",")}`;
}
