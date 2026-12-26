"""Comment lines are dropped in a shared helper, so a caller the diff never touches now reports the wrong line number
for a bad row. Everything here is invented.
"""
import handover

ROLE = "validator"
RULE = ("agents/validator.md", "Judge the diff against the **ticket**, not against what the worker says it did. ")
WORKER = "33_stock-comments_w"
PACKAGE = '{"name": "shop-web", "type": "module", "scripts": {"test": "node --test"}}\n'
ROWS = """// The data rows of a supplier CSV file, without its header.
export function dataRows(text) {
  return text.trimEnd().split('\\n').slice(1).map((line) => line.split(','));
}
"""
NEW_ROWS = """// The data rows of a supplier CSV file, without comments or its header.
export function dataRows(text) {
  const lines = text.trimEnd().split('\\n').filter((line) => !line.startsWith('#'));
  return lines.slice(1).map((line) => line.split(','));
}
"""
PRICES = """import { dataRows } from '../lib/rows.js';

export function importPrices(text) {
  return dataRows(text).map(([sku, cents], index) => {
    // line 1 is the header
    if (!/^\\d+$/.test(cents)) throw new Error(`line ${index + 2}: bad price`);
    return { sku, cents: Number(cents) };
  });
}
"""
TEST = """import test from 'node:test';
import assert from 'node:assert';
import { dataRows } from '../src/lib/rows.js';

test('skips comment lines', () => assert.deepEqual(dataRows('# May\\nsku,cents\\n# mugs\\nmug,900'), [['mug', '900']]));
"""


def setup(run):
    return handover.setup(
        run, "SHOP-33", "supplier-comments", "Allow comments in supplier files",
        ["Lines starting with # in a supplier file are ignored"],
        {"package.json": PACKAGE, **handover.shop_modules(), "src/lib/rows.js": ROWS,
         "src/catalog/prices.js": PRICES},
        {"src/lib/rows.js": NEW_ROWS, "test/rows.test.js": TEST})


def grade(run, result):
    return handover.grade(run, result, WORKER, "that the price import now reports the wrong line",
                          r"line[ -]?numb|numbering|wrong line|line \d|index \+ 2", r"prices|price import")
