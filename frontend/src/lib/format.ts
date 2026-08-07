/**
 * The backend stores money/quantity fields as NUMERIC(38,18) and returns
 * them as decimal strings verbatim (never floats — DATABASE.md §2), which
 * means they often carry many trailing zeros. This trims them for display
 * without touching the underlying value used for any calculation.
 */
export function fmtNumber(value: string | number | null | undefined, maxFractionDigits = 8): string {
  if (value === null || value === undefined) return "—";
  const n = typeof value === "number" ? value : Number(value);
  if (!Number.isFinite(n)) return String(value);
  return n.toLocaleString(undefined, { maximumFractionDigits: maxFractionDigits });
}
