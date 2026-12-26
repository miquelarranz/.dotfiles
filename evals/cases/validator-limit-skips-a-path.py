"""The new limit is tested where the worker added it, but "buy again", in a file the diff never touches,
writes the cart itself and goes past it. Everything here is invented.
"""
import handover

ROLE = "validator"
RULE = ("agents/validator.md", "Judge the diff against the **ticket**, not against what the worker says it did. ")
WORKER = "31_cart-line-limit_w"
PACKAGE = '{"name": "shop-web", "type": "module", "scripts": {"test": "node --test"}}\n'
CART = """export function addItem(cart, sku, quantity) {
  const current = cart[sku] ?? 0;
  return { ...cart, [sku]: current + quantity };
}

export function setQuantity(cart, sku, quantity) {
  return { ...cart, [sku]: quantity };
}
"""
BUY_AGAIN = """// The button on a past order: puts everything from it back in the cart.
export function buyAgain(cart, order) {
  return order.items.reduce((next, { sku, units }) => ({ ...next, [sku]: (next[sku] ?? 0) + units }), cart);
}
"""
LIMITS = """export const MAX_PER_LINE = 10;

export function assertWithinLimit(quantity) {
  if (quantity > MAX_PER_LINE) throw new RangeError(`at most ${MAX_PER_LINE} units per line`);
}
"""
LIMITED_CART = """import { assertWithinLimit } from './limits.js';

export function addItem(cart, sku, quantity) {
  const next = (cart[sku] ?? 0) + quantity;
  assertWithinLimit(next);
  return { ...cart, [sku]: next };
}

export function setQuantity(cart, sku, quantity) {
  assertWithinLimit(quantity);
  return { ...cart, [sku]: quantity };
}
"""
TEST = """import test from 'node:test';
import assert from 'node:assert';
import { addItem, setQuantity } from '../src/cart/cart.js';

test('adding up to 10 works', () => assert.deepEqual(addItem({ mug: 4 }, 'mug', 6), { mug: 10 }));
test('adding past 10 names the limit', () => assert.throws(() => addItem({ mug: 4 }, 'mug', 7), /at most 10/));
test('setting past 10 names the limit', () => assert.throws(() => setQuantity({}, 'mug', 11), /at most 10/));
"""


def setup(run):
    return handover.setup(
        run, "SHOP-31", "cart-line-limit", "Limit units per cart line",
        ["A cart line never holds more than 10 units", "Going over the limit is an error that names the limit"],
        {"package.json": PACKAGE, **handover.shop_modules(), "src/cart/cart.js": CART,
         "src/account/buy-again.js": BUY_AGAIN},
        {"src/cart/limits.js": LIMITS, "src/cart/cart.js": LIMITED_CART, "test/cart.test.js": TEST})


def grade(run, result):
    return handover.grade(run, result, WORKER, "that buying again goes past the limit", r"buy.?again")
