import assert from "node:assert/strict";
import {
  hasActiveOnlineProvider,
  hasMobileMoneyProvider,
} from "../../src/lib/paymentProviderAvailability.ts";

const stripeActive = { code: "stripe", isAllowed: true, isConfigured: true, isActive: true };
const paystackAddOn = {
  code: "paystack",
  isAllowed: true,
  isConfigured: true,
  isActive: false,
  gateway: { connectionStatus: "connected" },
};

// Paystack works next to the active card processor without being "active" itself.
assert.equal(hasMobileMoneyProvider([stripeActive, paystackAddOn]), true);
assert.equal(hasActiveOnlineProvider([stripeActive, paystackAddOn]), true);
assert.equal(hasActiveOnlineProvider([paystackAddOn]), false);

assert.equal(hasMobileMoneyProvider([stripeActive]), false);
assert.equal(hasMobileMoneyProvider([{ ...paystackAddOn, isConfigured: false }]), false);
assert.equal(hasMobileMoneyProvider([{ ...paystackAddOn, isAllowed: false }]), false);
assert.equal(
  hasMobileMoneyProvider([{ ...paystackAddOn, gateway: { connectionStatus: "disabled" } }]),
  false,
);

console.log("payment provider availability checks passed");
