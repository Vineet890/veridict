/**
 * FE-05: Exact decimal-string financial helpers using BigInt minor units (cents).
 * Avoids IEEE-754 floating-point drift in browser totals and display formatting.
 */

export function parseMinorUnits(value: string | null | undefined, scale = 2): bigint | null {
  if (value == null) return null;
  const trimmed = value.trim();
  if (!/^-?\d+(?:\.\d+)?$/.test(trimmed)) return null;
  const negative = trimmed.startsWith("-");
  const unsigned = negative ? trimmed.slice(1) : trimmed;
  const [intPart, fracRaw = ""] = unsigned.split(".");
  const padded = (fracRaw + "0".repeat(scale + 1)).slice(0, scale + 1);
  const kept = padded.slice(0, scale);
  const nextDigit = Number(padded[scale] ?? "0");
  let minor = BigInt(intPart || "0") * BigInt(10 ** scale) + BigInt(kept || "0");
  // ROUND_HALF_UP for display parity only; backend Decimal ROUND_HALF_EVEN is authoritative.
  if (nextDigit >= 5) minor += 1n;
  return negative ? -minor : minor;
}

export function formatMinorUnits(minor: bigint, currency = "USD", scale = 2): string {
  const negative = minor < 0n;
  const abs = negative ? -minor : minor;
  const divisor = BigInt(10 ** scale);
  const whole = abs / divisor;
  const frac = (abs % divisor).toString().padStart(scale, "0");
  const grouped = whole.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ",");
  const symbol = currency.toUpperCase() === "USD" ? "$" : `${currency.toUpperCase()} `;
  return `${negative ? "-" : ""}${symbol}${grouped}.${frac}`;
}

export function formatDecimalMoney(value: string | null | undefined, currency = "USD"): string {
  const minor = parseMinorUnits(value, 2);
  if (minor === null) return "UNASSESSED";
  return formatMinorUnits(minor, currency, 2);
}

export function sumDecimalStrings(values: Array<string | null | undefined>): string {
  let total = 0n;
  for (const v of values) {
    const m = parseMinorUnits(v, 2);
    if (m !== null) total += m;
  }
  const negative = total < 0n;
  const abs = negative ? -total : total;
  const whole = abs / 100n;
  const frac = (abs % 100n).toString().padStart(2, "0");
  return `${negative ? "-" : ""}${whole.toString()}.${frac}`;
}

export function isValidPositiveDecimal(raw: string, maxScale = 6): boolean {
  const trimmed = raw.trim();
  if (!/^\d+(?:\.\d+)?$/.test(trimmed)) return false;
  const frac = trimmed.split(".")[1] ?? "";
  if (frac.length > maxScale) return false;
  const normalized = trimmed.replace(".", "");
  return BigInt(normalized || "0") > 0n;
}

export function multiplyDecimalStrings(
  aRaw: string | number,
  bRaw: string | number,
  outScale = 2
): string {
  const a = String(aRaw).trim();
  const b = String(bRaw).trim();
  if (!/^-?\d+(?:\.\d+)?$/.test(a) || !/^-?\d+(?:\.\d+)?$/.test(b)) return "0.00";
  const neg = a.startsWith("-") !== b.startsWith("-");
  const ua = a.replace(/^-/, "");
  const ub = b.replace(/^-/, "");
  const [ai, af = ""] = ua.split(".");
  const [bi, bf = ""] = ub.split(".");
  const inScale = af.length + bf.length;
  const prod = BigInt((ai + af) || "0") * BigInt((bi + bf) || "0");
  let scaled: bigint;
  if (inScale > outScale) {
    const div = 10n ** BigInt(inScale - outScale);
    const rem = prod % div;
    scaled = prod / div;
    if (rem * 2n >= div) scaled += 1n;
  } else {
    scaled = prod * 10n ** BigInt(outScale - inScale);
  }
  const divisor = 10n ** BigInt(outScale);
  const whole = scaled / divisor;
  const frac = (scaled % divisor).toString().padStart(outScale, "0");
  return `${neg && scaled > 0n ? "-" : ""}${whole.toString()}.${frac}`;
}
