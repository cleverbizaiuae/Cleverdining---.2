import assert from "node:assert/strict";
import test from "node:test";
import { addCartLine, cartLineKey, toLineRequest } from "../../src/context/cart-lines.ts";

test("a request is sent as an allergy only when the guest ticks the box", () => {
  assert.deepEqual(toLineRequest(" Nuts ", true), { allergies: "Nuts", allergy: true });
  assert.deepEqual(toLineRequest("", true), { allergies: "", allergy: true });
  assert.deepEqual(toLineRequest(" No ice ", false), { notes: "No ice" });
  assert.deepEqual(toLineRequest("  ", false), {});
});

test("the same dish merges only when the request matches", () => {
  let cart = addCartLine<{ id: number; quantity: number; allergies?: string; allergy?: boolean }>([], { id: 1, quantity: 1 });
  cart = addCartLine(cart, { id: 1, quantity: 2 });
  cart = addCartLine(cart, { id: 1, quantity: 1, ...toLineRequest("Nuts", true) });
  assert.deepEqual(cart.map((line) => line.quantity), [3, 1]);
  assert.notEqual(cartLineKey(cart[0]), cartLineKey(cart[1]));
});
