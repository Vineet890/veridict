import assert from "node:assert/strict";
import { test } from "node:test";

import {
  formatDecimalMoney,
  parseMinorUnits,
  sumDecimalStrings,
} from "../src/lib/money.ts";

test("FE-05 exact decimal parsing avoids floating point drift", () => {
  assert.equal(parseMinorUnits("0.10"), 10n);
  assert.equal(parseMinorUnits("-0.01"), -1n);
  assert.equal(parseMinorUnits("999999999.99"), 99999999999n);
  assert.equal(parseMinorUnits("1234567.89"), 123456789n);
  assert.equal(sumDecimalStrings(["0.10", "0.20"]), "0.30");
  assert.equal(sumDecimalStrings(["100.00", null, "0.50"]), "100.50");
  assert.equal(formatDecimalMoney("1234567.8"), "$1,234,567.80");
  assert.equal(formatDecimalMoney("-42.5", "EUR"), "-EUR 42.50");
  assert.equal(formatDecimalMoney(null), "UNASSESSED");
  assert.equal(formatDecimalMoney("NaN"), "UNASSESSED");
  assert.equal(formatDecimalMoney(""), "UNASSESSED");
});
