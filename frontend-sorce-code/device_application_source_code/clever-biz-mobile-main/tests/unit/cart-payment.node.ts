import assert from "node:assert/strict";
import { checkoutProviderFor, shouldStartCheckoutAfterOrder } from "../../src/pages/cart-payment.ts";

assert.equal(shouldStartCheckoutAfterOrder("awaiting_payment", "card"), true);
assert.equal(shouldStartCheckoutAfterOrder(" AWAITING_PAYMENT ", "card"), true);
assert.equal(shouldStartCheckoutAfterOrder("pending", "card"), false);
assert.equal(shouldStartCheckoutAfterOrder("preparing", "card"), false);
assert.equal(shouldStartCheckoutAfterOrder(undefined, "card"), false);
assert.equal(shouldStartCheckoutAfterOrder("awaiting_payment", "cash"), false);
assert.equal(shouldStartCheckoutAfterOrder("awaiting_payment", "mobile_money"), true);
assert.equal(shouldStartCheckoutAfterOrder("pending", "mobile_money"), false);

assert.equal(checkoutProviderFor("card"), "card");
assert.equal(checkoutProviderFor("mobile_money"), "paystack");

console.log("post-order checkout guard checks passed");
