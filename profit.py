"""BLOCK 1 of 3: THE CALCULATOR. Shopee files in, stock cost and what is left after it out."""
import glob
import os
import re
import sys
from functools import lru_cache

import pandas as pd

ORDER = "หมายเลขคำสั่งซื้อ"


class FileProblem(Exception):
    """A file is missing or wrong. The message is shown to the user."""


# ---------- 1. Load the files ----------

def dates_in(path):
    """'Order.all.20261201_20261215.xlsx' -> ('2026-12-01', '2026-12-15')"""
    start, end = re.search(r"\.(\d{8})_(\d{8})\.xlsx$", path).groups()
    return tuple(f"{d[:4]}-{d[4:6]}-{d[6:]}" for d in (start, end))


def dated_files(data_dir, kind):
    """Every file of this kind with dates in its name. Skips Chrome's copies like '... (1).xlsx'."""
    return [f for f in glob.glob(f"{data_dir}/{kind}*.xlsx") if re.search(r"\.\d{8}_\d{8}\.xlsx$", f)]


def months_in(path):
    """Every month a file touches: ['2026-11', '2026-12']"""
    start, end = dates_in(path)
    return [str(m) for m in pd.period_range(start[:7], end[:7], freq="M")]


def oldest_first(files):
    return sorted(files, key=lambda f: dates_in(f)[::-1])


def remove_old_files(data_dir):
    """Once 1-31 Dec is here, 1-15 Dec is not needed. Delete a file only if a newer file of the same
    kind covers all its dates AND contains every one of its orders. Returns the deleted names."""
    def order_numbers(path):
        table = load_income(path) if "Income" in path else read_orders(path)
        return set(table[ORDER])

    removed = []
    for kind in ("Income", "Order.all"):
        files = oldest_first(dated_files(data_dir, kind))
        for i, old in enumerate(files):
            start, end = dates_in(old)
            for new in files[i + 1:]:
                if dates_in(new)[0] <= start and dates_in(new)[1] >= end and order_numbers(old) <= order_numbers(new):
                    os.remove(old)
                    removed.append(os.path.basename(old))
                    break
    return removed


def read_orders(path):
    return _read_orders(path, os.path.getmtime(path))


@lru_cache(maxsize=64)                      # remember files already read, since two months share each one
def _read_orders(path, modified):
    return pd.read_excel(path, dtype={ORDER: str}, 
                         usecols=[ORDER, "ชื่อสินค้า", "ชื่อตัวเลือก", "จำนวน", "จำนวนที่ส่งคืน", "วันที่ทำการสั่งซื้อ"])


def load_orders(data_dir, month):
    """This month's and last month's orders. A payout can be for an order placed last month."""
    wanted = {month, str(pd.Period(month) - 1)}
    files = [f for f in oldest_first(dated_files(data_dir, "Order.all")) if wanted & set(months_in(f))]
    if not files:
        raise FileProblem(f"no orders file for {month}")
    orders = pd.DataFrame(columns=[ORDER])
    for f in files:
        new = read_orders(f)
        orders = pd.concat([orders[~orders[ORDER].isin(new[ORDER])], new])     # in two files: keep the newer one
    return orders


def load_income(path):
    income = pd.read_excel(path, sheet_name="Income", header=5)
    income = income[income[ORDER].notna()].copy()
    income[ORDER] = income[ORDER].astype(str)
    income["paid_on"] = pd.to_datetime(income["วันที่โอนชำระเงินสำเร็จ"])     # the day Shopee released the money
    return income


def halves_in(path):
    """Which half-months does this income file cover? half 1 = the 1st to 15th, half 2 = the 16th to month end."""
    start, end = dates_in(path)
    if start[8:] not in ("01", "16"):
        raise FileProblem(f"{os.path.basename(path)} must start on the 1st or the 16th")
    halves = []
    for month in months_in(path):
        last_day = pd.Period(month).days_in_month
        halves += [{"month": month, "half": 1, "start": f"{month}-01", "end": f"{month}-15"},
                   {"month": month, "half": 2, "start": f"{month}-16", "end": f"{month}-{last_day}"}]
    halves = [h for h in halves if start <= h["start"] <= end]
    for h in halves:
        h["data_until"] = min(h["end"], end)
    return halves


# ---------- 2. Turn the master sheet into a lookup list ----------

def key_of(title, option):
    """A product is identified by its Shopee title + option."""
    return (str(title).strip(), "" if pd.isna(option) else str(option).strip())


def own_stock_date(value, where):
    """The own_stock_from column: the first day you sold your own stock. Empty = it is mom's stock."""
    if pd.isna(value) or str(value).strip() == "":
        return None
    if isinstance(value, str):
        try:                                    # 2026-12-09, or Thai style 9/12/2026
            return pd.to_datetime(value.strip(), format="%Y-%m-%d" if re.match(r"\d{4}-", value.strip()) else "%d/%m/%Y")
        except ValueError:
            pass
    elif hasattr(value, "year"):
        return pd.Timestamp(value)
    raise FileProblem(f"own_stock_from for {where} must be a date like 2026-12-09, not '{value}'")


def read_master(master):
    products = {}
    for category, tab in master.items():
        if category.startswith("_"):        # skip _template and _stock
            continue
        for _, row in tab.iterrows():
            if pd.isna(row["title"]):
                continue
            products[key_of(row["title"], row["option"])] = {
                "category": category,
                "short_name": row["short_name"],
                "cost": row["cost"],
                "own_from": own_stock_date(row.get("own_stock_from"), f"{row['short_name']} ({category})"),
            }
    return products


# ---------- 3. Calculate one half of a month ----------

def calculate_half(income, orders, products):
    """income = only the orders Shopee paid for in this half."""
    unknown = {"category": "ไม่อยู่ในชีท", "short_name": None, "cost": float("nan"), "own_from": None}

    # 3a. Take the products inside those orders and look up each one's cost
    lines = orders[orders[ORDER].isin(set(income[ORDER]))].copy()
    info = [products.get(key_of(t, o), unknown) for t, o in zip(lines["ชื่อสินค้า"], lines["ชื่อตัวเลือก"])]
    lines["category"] = [i["category"] for i in info]
    lines["product"] = [i["short_name"] or str(t)[:40] for i, t in zip(info, lines["ชื่อสินค้า"])]
    lines["option"] = lines["ชื่อตัวเลือก"].fillna("")
    lines["units"] = lines["จำนวน"]
    lines["unit_cost"] = pd.to_numeric(pd.Series([i["cost"] for i in info], index=lines.index, dtype=float))
    lines["line_cost"] = lines["unit_cost"] * lines["units"]

    # 3b. Add the products up into one row per order
    per_order = lines.groupby(ORDER).agg(
        cost=("line_cost", "sum"),
        all_known=("unit_cost", lambda c: bool(c.notna().all())),   # False if any product has no cost
    ).reset_index()

    # 3c. Put the money Shopee paid next to the cost of each order
    money = income[[ORDER, "paid_on", "จำนวนเงินทั้งหมดที่โอนแล้ว (฿)", "สินค้าราคาปกติ", "จำนวนเงินที่ทำการคืนให้ผู้ซื้อ"]].copy()
    money.columns = [ORDER, "paid_on", "transferred", "list_price", "refund"]
    money["revenue"] = money["list_price"] + money["refund"]
    result = money.merge(per_order, on=ORDER, how="left")
    result["all_known"] = result["all_known"].eq(True)      # an order missing from the orders file = unknown too

    # 3d. Returned orders: the goods came back, so they cost nothing
    returned = result["transferred"] <= 0
    result.loc[returned, "cost"] = 0
    # Packing supplies and ads are not here: they are entered on the web page, see db.py
    result["gross"] = result["transferred"] - result["cost"]

    # 3e. Totals use only orders where every product has a cost. The rest is reported, not guessed.
    known = result[result["all_known"]]
    summary = {
        "orders_paid": len(result),
        "orders_costed": len(known),
        "orders_unmatched": int((~result[ORDER].isin(lines[ORDER])).sum()),
        "revenue_all": float(result["revenue"].sum()),
        "revenue": float(known["revenue"].sum()),
        "transferred": float(known["transferred"].sum()),
        "stock_cost": float(known["cost"].sum()),
        "gross": float(known["gross"].sum()),           # money left before spending and ads
    }

    # 3f. Pay mom. Separate from the margin: it counts every product that came from her stock and has a cost,
    #     even if another product in the same order has no cost.
    #     Goods that came back are not owed: refunded orders, and refunded items inside an order.
    ordered_on = pd.to_datetime(lines["วันที่ทำการสั่งซื้อ"])
    lines["own"] = [bool(i["own_from"] is not None and day >= i["own_from"]) for i, day in zip(info, ordered_on)]
    refunded = lines[ORDER].isin(result.loc[result["refund"] < 0, ORDER])
    came_back = lines["จำนวนที่ส่งคืน"].fillna(0).where(refunded, 0)
    lines["mom_units"] = (lines["units"] - came_back).where(~lines["own"] & ~lines[ORDER].isin(result.loc[returned, ORDER]), 0)
    lines["mom_cost"] = (lines["unit_cost"] * lines["mom_units"]).fillna(0)
    summary["mom_cost"] = float(lines["mom_cost"].sum())
    summary["mom_unknown"] = int(lines.loc[lines["unit_cost"].isna(), "mom_units"].sum())     # items with no cost

    # 3g. Units sold per product (returned orders left out)
    sold = lines[~lines[ORDER].isin(result.loc[returned, ORDER])].copy()
    sold["counted_cost"] = sold["line_cost"].where(sold[ORDER].isin(known[ORDER]), 0)
    by_product = sold.groupby(["category", "product", "option"]).agg(
        units=("units", "sum"),
        stock_cost=("counted_cost", "sum"),
        has_cost=("unit_cost", lambda c: bool(c.notna().all())),
        mom_units=("mom_units", "sum"),
        mom_cost=("mom_cost", "sum"),
    ).reset_index().sort_values("units", ascending=False)
    return summary, by_product, result


def calculate_months(data_dir="data", months=None):
    """Calculate every half of these months (default: the newest month).
    Returns ([(summary, by_product, result), ...], [problems])"""
    income_files = oldest_first(dated_files(data_dir, "Income"))
    if not income_files:
        raise FileProblem("Missing the Shopee income file")
    if not os.path.exists(f"{data_dir}/master_product.xlsx"):
        raise FileProblem("Missing master_product.xlsx")
    months = months or {max(months_in(f)[-1] for f in income_files)}

    # Choose one income file per half. Newer files come later in the list, so they win.
    plan = {}
    for path in income_files:
        for h in halves_in(path):
            if h["month"] in months:
                plan[h["month"], h["half"]] = (path, h)

    products = read_master(pd.read_excel(f"{data_dir}/master_product.xlsx", sheet_name=None))   # None = every tab
    incomes = {path: load_income(path) for path, _ in plan.values()}
    done, problems = [], []
    for month in sorted({month for month, _ in plan}):
        try:
            orders = load_orders(data_dir, month)
        except FileProblem as problem:
            problems.append(str(problem))       # skip this month, still do the others
            continue
        for half in (1, 2):
            if (month, half) in plan:
                path, h = plan[month, half]
                income = incomes[path]
                in_half = income["paid_on"].between(h["start"], h["end"] + " 23:59:59")
                summary, by_product, result = calculate_half(income[in_half], orders, products)
                done.append(({**h, **summary}, by_product, result))
    return done, problems


# ---------- 4. Excel report ----------

def save_report(summary, by_product, result, output_dir="output"):
    os.makedirs(output_dir, exist_ok=True)
    path = f"{output_dir}/report_{summary['start']}_to_{summary['end']}.xlsx"
    with pd.ExcelWriter(path) as writer:
        pd.DataFrame([summary]).to_excel(writer, sheet_name="Summary", index=False)
        by_product.to_excel(writer, sheet_name="Products", index=False)
        result.to_excel(writer, sheet_name="Orders", index=False)
    return path


# Still works without the web page: python3 profit.py   or   python3 profit.py 2026-11
if __name__ == "__main__":
    try:
        done, problems = calculate_months(months=set(sys.argv[1:]) or None)
    except FileProblem as problem:
        sys.exit(str(problem))
    for summary, by_product, result in done:
        for name, value in summary.items():
            print(f"{name}: {value}")
        print("saved", save_report(summary, by_product, result), "\n")
    for problem in problems:
        print("Skipped:", problem)
