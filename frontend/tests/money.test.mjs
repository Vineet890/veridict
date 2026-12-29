import assert from "node:assert/strict";
import test from "node:test";

import {
  formatDecimalMoney,
  isValidPositiveDecimal,
  multiplyDecimalStrings,
  parseMinorUnits,
  sumDecimalStrings,
} from "../src/lib/money.ts";

test("FE-05 exact decimal parsing avoids floating point drift", () => {
  assert.equal(parseMinorUnits("0.10"), 10n);
  assert.equal(sumDecimalStrings(["0.1", "0.2"]), "0.30");
  assert.equal(sumDecimalStrings(["199999999999999.99", "0.01"]), "200000000000000.00");
  assert.equal(formatDecimalMoney("1234567.895", "USD"), "$1,234,567.90");
  assert.equal(formatDecimalMoney("-42.5", "USD"), "-$42.50");
  assert.equal(formatDecimalMoney(null), "UNASSESSED");
  assert.equal(formatDecimalMoney("NaN"), "UNASSESSED");
  assert.equal(formatDecimalMoney("Infinity"), "UNASSESSED");
});

test("FIN-03 exact BigInt multiply and positive decimal validation", () => {
  assert.equal(multiplyDecimalStrings("0.1", "0.2", 2), "0.02");
  assert.equal(multiplyDecimalStrings("3", "19.99", 2), "59.97");
  assert.equal(multiplyDecimalStrings("123456789", "100.005", 2), "12346296183.95");
  assert.equal(multiplyDecimalStrings("-2.5", "4", 2), "-10.00");
  assert.equal(multiplyDecimalStrings("NaN", "10", 2), "0.00");
  assert.equal(isValidPositiveDecimal("10.123456"), true);
  assert.equal(isValidPositiveDecimal("10.1234567"), false);
  assert.equal(isValidPositiveDecimal("0"), false);
  assert.equal(isValidPositiveDecimal("-5"), false);
  assert.equal(isValidPositiveDecimal("1e5"), false);
  assert.equal(isValidPositiveDecimal("Infinity"), false);
});
