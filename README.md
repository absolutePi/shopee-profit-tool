# Shopee Profit Tool

A Python script that calculates the real profit and stock cost of each Shopee payout for my family's kitchenware shop.

## The problem
My mom supplies the stock, and I run the online shop. I pay her back the cost of goods from each Shopee payout. Before this tool, I estimated that amount with a flat 15% margin, because Shopee's income report shows money per order but not which products were in it. The estimate was off, so the split between us was wrong every payout.

## How it works
1. **Income file** (Shopee → รายรับของฉัน → โอนเงินแล้ว): one row per paid order with the exact amount transferred after all fees. This is the source of truth for money.
2. **Orders files** (Shopee → คำสั่งซื้อของฉัน, last month and this month): which products and quantities were in each order. Two months are needed because a payout can be for an order placed last month.
3. **Master product sheet**: my cost per product and option.

The script matches each paid order to its products by order number, looks up each product's cost, and calculates per order:

left after stock = amount transferred − stock cost

Then per period: real margin = left after stock − ads − spending. Both are logs of real amounts, each counted in the period its date falls in. Nothing is estimated per order.

Rules:
- Orders containing a product with no known cost are skipped and reported, not guessed.
- Returned orders (Shopee paid nothing) count as zero stock cost, since the goods go back to stock.

The month comes from the dates in the income file's name.

## What I found
- My flat 15% margin estimate was too high. The real margin was several percentage points lower, so I'd been underpaying my mom for stock.
- Shopee's fees aren't random. They follow fixed formulas: commission, service fee and transaction fee are percentages of price, plus a ฿1 fixed fee per order. That makes per-product fees exactly calculable, which is the next feature.

## How to use
1. Install once: `python3 -m pip install flask pandas openpyxl`
2. Start it: double-click `start.command`, or run `python3 app.py`. It opens http://127.0.0.1:8000.
3. Drop the Shopee files anywhere on the page, with their original names. Many months at once is fine. Each month needs its income file, its orders file and the orders file of the month before. Add `master_product.xlsx` when costs change.
4. Pick a year and month, then the whole month, 1–15 or 16–end, to see revenue, real margin and margin %.
5. Log ads and spending with the buttons under the numbers. "Products sold" shows what was in the orders.
6. "Pay mom" is separate from the margin. It adds up the cost of every item sold from my mom's stock and subtracts what I already paid her for that month. For products I stock myself, put the first day I sold my own stock in a column named `own_stock_from` in the master sheet (like 2026-12-09). Orders from that day on are not owed to her.

Download a month's final files on the 1st or later, or payouts from the last evening are missed.

Periods go by the date Shopee released the money. Uploading the same month again replaces that month's saved numbers.

`python3 profit.py` still works without the web page.

## The code
- `profit.py`: the calculator. Reads the files, returns profit and stock cost.
- `db.py`: the memory. Stores one result per half-month in SQLite.
- `app.py` and `templates/index.html`: the web page.

`data/` and `output/` are excluded from Git because they contain financial data.

## Built with
Python, pandas, openpyxl, Flask, SQLite. Built with help from AI tools; I designed the payout logic and rules, prepared the data, and verified the results against real Shopee payouts.