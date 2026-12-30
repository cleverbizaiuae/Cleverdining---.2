import assert from "node:assert/strict";
import { servedCourse } from "../../src/lib/servingTime.ts";

assert.equal(servedCourse("Grill"), null);
assert.equal(servedCourse("Soft Drinks"), "drink");
assert.equal(servedCourse("Coffee & Hot Drinks"), "coffee");
assert.equal(servedCourse("Desserts"), "dessert");
assert.equal(servedCourse(undefined), null);

console.log("serving time checks passed");
