import assert from "node:assert/strict";
import { shortTableName, tableLabel } from "../../src/lib/tableLabel.ts";

assert.equal(tableLabel("Table 1"), "Table 1");
assert.equal(tableLabel("7"), "Table 7");
assert.equal(tableLabel("table"), "Table table");
assert.equal(tableLabel("Terrace 2"), "Table Terrace 2");
assert.equal(tableLabel(""), "Table –");
assert.equal(shortTableName("Table 12"), "12");

console.log("table label checks passed");
