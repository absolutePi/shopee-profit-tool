# Shopee Profit Tool

A Python script that calculates the real profit and stock cost of each Shopee payout for my family's kitchenware shop.

## The problem
My mom supplies the stock, and I run the online shop. I pay her back the cost of goods from each Shopee payout. Before this tool, I estimated that amount with a flat 15% margin, because Shopee's income report shows money per order but not which products were in it. The estimate was off, so the split between us was wrong every payout.

## How it works
1. **Income file** (Shopee → รายรับของฉัน → โอนเงินแล้ว): one row per paid order with the exact amount transferred after all fees. This is the source of truth for money.
2. **Orders files** (Shopee → คำสั่งซื้อของฉัน, last month and this month): which products and quantities were in each order. Two months are needed because a payout can be for an order placed last month.
3. **Master product sheet**: my cost and packing cost per product and option.

The script matches each paid order to its products by order number, looks up each product's cost, and calculates per order:

profit = amount transferred − stock cost − packing cost

Rules:
- Orders containing a product with no known cost are skipped and reported, not guessed.
- Returned orders (Shopee paid nothing) count as zero stock cost, since the goods go back to stock.

The month is picked automatically from the run date: before the 10th it reports last month, from the 10th on it reports this month so far.

## What I found
- My flat 15% margin estimate was too high. The real margin was several percentage points lower, so I'd been underpaying my mom for stock.
- Shopee's fees aren't random. They follow fixed formulas: commission, service fee and transaction fee are percentages of price, plus a ฿1 fixed fee per order. That makes per-product fees exactly calculable, which is the next feature.

## How to use
1. Put the files in `data/`, named:
   - `income_YYYY-MM.xlsx`
   - `orders_YYYY-MM.xlsx` (last month and this month)
   - `master_product.xlsx`
2. Run `python profit.py`.
3. The report is saved to output/report_<month>_run<date>.xlsx: a Summary sheet (revenue, Shopee fees, stock and packing cost, profit, margin on payout and on revenue) and a per-order sheet.

I withdraw from Shopee on the 1st and 15th:
- **15th:** run it → stock cost so far = x. Pay x.
- **1st:** run it → full-month stock cost = y. Pay y − x.

`data/` and `output/` are excluded from Git because they contain financial data.

## Built with
Python, pandas, openpyxl. Built with help from AI tools; I designed the payout logic and rules, prepared the data, and verified the results against real Shopee payouts.