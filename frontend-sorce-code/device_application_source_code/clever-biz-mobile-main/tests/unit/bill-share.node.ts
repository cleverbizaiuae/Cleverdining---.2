import assert from "node:assert/strict";
import { evenShare, tipFor } from "../../src/lib/billShare.ts";

const order = (total: number, tip = 0, remaining = total) => ({ total, tip, remaining });

// Shares round up, so the table never ends a cent short.
assert.equal(evenShare([order(100)], 2), 50);
assert.equal(evenShare([order(100)], 3), 33.34);
assert.equal(evenShare([order(40), order(60)], 4), 25);

// The share stays the same after someone paid, and the last guest pays what is left.
assert.equal(evenShare([order(100, 0, 50)], 2), 50);
assert.equal(evenShare([order(100, 0, 33.32)], 3), 33.32);

// One guest's tip does not raise the next guest's share.
assert.equal(evenShare([order(105, 5, 50)], 2), 50);
assert.equal(evenShare([], 2), 0);
assert.equal(evenShare([order(100)], 0), 100);

assert.equal(tipFor("none", "9", 100), 0);
assert.equal(tipFor("15", "", 33.34), 5);
assert.equal(tipFor("custom", "7.5", 100), 7.5);
assert.equal(tipFor("custom", "-5", 100), 0);
assert.equal(tipFor("custom", "abc", 100), 0);

console.log("bill share checks passed");
