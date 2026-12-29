import assert from "node:assert/strict";
import { test } from "node:test";

// Mirrors frontend/src/lib/money.ts BigInt minor-unit logic cleanly with zero extra deps.
import {
  formatDecimalMoney,
  parseMinorUnits,
  sumDecimalStrings,
} from "../src/lib/money.ts";

test("FE-05 exact decimal parsing avoids floating point drift", () => {
  assert.equal(parseMinorUnits("0.10"), 10n);
  assert.equal(parseMinorUnits("1234567.89"), 123456789n);
  assert.equal(sumDecimalStrings(["0.10", "0.20"]), "0.30");
  assert.equal(formatDecimalMoney("1234567.8"), "$1,234,567.80");
  assert.equal(formatDecimalMoney(null), "UNASSESSED");
  assert.equal(formatDecimalMoney("NaN"), "UNASSESSED");
});
