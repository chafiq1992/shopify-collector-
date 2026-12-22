import test from "node:test";
import assert from "node:assert/strict";
import {
  DELIVERY_COMPANIES,
  RETIRED_DELIVERY_COMPANIES,
  companiesForFilter,
  isCompanyTag,
  isRetiredCompanyTag,
  selectableEnvoyCompanies,
} from "../src/lib/deliveryCompanies.js";

test("agents are offered the new companies and never the replaced ones", () => {
  for (const tag of ["casa", "mab", "glog"]) assert.ok(DELIVERY_COMPANIES.includes(tag));
  for (const tag of RETIRED_DELIVERY_COMPANIES) assert.ok(!DELIVERY_COMPANIES.includes(tag));
});

test("a replaced company's tag is still recognized, so it can be swapped out", () => {
  assert.equal(["cod 22/12/26", "FAST"].find(isCompanyTag), "FAST");
  assert.ok(isRetiredCompanyTag(" 12Livery "));
  assert.ok(!isRetiredCompanyTag("casa"));
  assert.ok(!isCompanyTag("breakfast"));
});

test("a filter lists a replaced company only while its orders are in the list", () => {
  assert.deepEqual(companiesForFilter(["casa, pc", null]), DELIVERY_COMPANIES);
  assert.deepEqual(companiesForFilter(["pc, 12Livery"]), [...DELIVERY_COMPANIES, "12livery"]);
  assert.deepEqual(companiesForFilter([], "fast"), [...DELIVERY_COMPANIES, "fast"]);
});

test("the label popup hides replaced companies except the parcel's own", () => {
  const all = [{ id: 13, name: "yourfastdelivery", hidden: true }, { id: 18, name: "Maberr", hidden: false }, { id: 1, name: "marrakech" }];
  assert.deepEqual(selectableEnvoyCompanies(all).map((c) => c.id), [18, 1]);
  assert.deepEqual(selectableEnvoyCompanies(all, "13").map((c) => c.id), [13, 18, 1]);
  assert.deepEqual(selectableEnvoyCompanies(undefined), []);
});
