"""BLOCK 2 of 3: THE MEMORY. Saves each half-month's result in one SQLite file, data/history.db."""
import sqlite3

TABLES = """
CREATE TABLE IF NOT EXISTS periods (
    month TEXT, half INTEGER,                -- '2026-12' and 1 (1st-15th) or 2 (16th-end)
    start TEXT, "end" TEXT, data_until TEXT,
    orders_paid INTEGER, orders_costed INTEGER, orders_unmatched INTEGER,
    revenue_all REAL, revenue REAL, transferred REAL, stock_cost REAL, gross REAL,
    PRIMARY KEY (month, half)                -- one row per half, so a re-run replaces the old row
);
CREATE TABLE IF NOT EXISTS log (                -- typed in by hand, so uploading files never touches it
    id INTEGER PRIMARY KEY, kind TEXT,          -- kind is 'ads' or 'spending'
    day TEXT, item TEXT, amount REAL
);
CREATE TABLE IF NOT EXISTS products (
    month TEXT, half INTEGER, category TEXT, product TEXT, option TEXT,
    units INTEGER, stock_cost REAL, has_cost INTEGER
);
CREATE TABLE IF NOT EXISTS mom_payments (       -- what you really paid mom. month = the month it pays for
    id INTEGER PRIMARY KEY, month TEXT, day TEXT, item TEXT, amount REAL
);
"""


def connect(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row             # lets us write row["profit"] instead of row[13]
    db.executescript(TABLES)
    move_old_tables(db)
    add_new_columns(db)
    return db


def add_new_columns(db):
    """Databases made before the "Pay mom" button don't have these columns yet."""
    for table, columns in (("periods", ("mom_cost REAL", "mom_unknown INTEGER")), ("products", ("mom_units INTEGER", "mom_cost REAL"))):
        have = {r["name"] for r in db.execute(f"PRAGMA table_info({table})")}
        for column in columns:
            if column.split()[0] not in have:
                db.execute(f"ALTER TABLE {table} ADD COLUMN {column}")


def move_old_tables(db):
    """The first version kept ads and spending in two separate tables. Move any rows into the log, once."""
    old = {r["name"] for r in db.execute("SELECT name FROM sqlite_master WHERE name IN ('ads', 'spending')")}
    with db:
        if "ads" in old:
            db.execute("""INSERT INTO log (kind, day, item, amount)
                SELECT 'ads', month || CASE half WHEN 1 THEN '-01' ELSE '-16' END, '', amount FROM ads WHERE amount > 0""")
            db.execute("DROP TABLE ads")
        if "spending" in old:
            db.execute("INSERT INTO log (kind, day, item, amount) SELECT 'spending', day, item, amount FROM spending")
            db.execute("DROP TABLE spending")


def save_period(db, summary, by_product):
    """Replace this half's result. 'with db' = either everything is saved or nothing is."""
    month, half = summary["month"], summary["half"]
    with db:
        names = ",".join(f'"{n}"' for n in summary)
        db.execute(f"INSERT OR REPLACE INTO periods ({names}) VALUES ({','.join('?' * len(summary))})",
                   list(summary.values()))
        db.execute("DELETE FROM products WHERE month = ? AND half = ?", [month, half])
        db.executemany("""INSERT INTO products (month, half, category, product, option, units, stock_cost, has_cost, mom_units, mom_cost)
                          VALUES (?,?,?,?,?,?,?,?,?,?)""", [
            (month, half, r.category, r.product, r.option, int(r.units), float(r.stock_cost), int(r.has_cost), int(r.mom_units), float(r.mom_cost))
            for r in by_product.itertuples()])


def add_log(db, kind, day, item, amount):
    with db:
        db.execute("INSERT INTO log (kind, day, item, amount) VALUES (?,?,?,?)", [kind, day, item, amount])


def delete_log(db, log_id):
    with db:
        db.execute("DELETE FROM log WHERE id = ?", [log_id])


def get_log(db, kind, start, end):
    return db.execute("SELECT * FROM log WHERE kind = ? AND day BETWEEN ? AND ? ORDER BY day DESC, id DESC",
                      [kind, start, end]).fetchall()


def log_total(db, kind, start, end):
    return sum(r["amount"] for r in get_log(db, kind, start, end))


def get_periods(db):
    """{(month, half): row}, with: real margin = what is left after stock - ads - spending.
    A log entry belongs to the period its date falls in."""
    rows = db.execute("""
        SELECT *, gross - (SELECT COALESCE(SUM(amount), 0) FROM log
                           WHERE day BETWEEN periods.start AND periods."end") AS profit
        FROM periods ORDER BY month DESC, half DESC""")
    return {(r["month"], r["half"]): r for r in rows}


ADD_UP = ("orders_paid", "orders_costed", "orders_unmatched", "revenue_all", "revenue", "transferred", "stock_cost", "gross")


def whole_month(periods, month, last_day, ads, spending):
    """Add 1-15 and 16-end together. If only one half has files, it is the month so far."""
    halves = [periods[month, h] for h in (1, 2) if (month, h) in periods]
    if not halves:
        return None
    total = {name: sum(h[name] for h in halves) for name in ADD_UP}
    total["profit"] = total["gross"] - ads - spending
    return {**total, "end": last_day, "data_until": max(h["data_until"] for h in halves)}


def add_mom_payment(db, month, day, item, amount):
    with db:
        db.execute("INSERT INTO mom_payments (month, day, item, amount) VALUES (?,?,?,?)", [month, day, item, amount])


def delete_mom_payment(db, payment_id):
    with db:
        db.execute("DELETE FROM mom_payments WHERE id = ?", [payment_id])


def get_mom_payments(db, month):
    return db.execute("SELECT * FROM mom_payments WHERE month = ? ORDER BY day DESC, id DESC", [month]).fetchall()


def pay_mom(periods, month, paid):
    """{0: whole month, 1: first half, 2: second half}, each with cost, paid, owed and unknown.
    Payments belong to the month. They cover 1-15 first, and whatever is left covers 16-end."""
    result, left = {}, paid
    for half in (1, 2):
        p = periods.get((month, half))
        if p is None or p["mom_cost"] is None:
            continue
        used = left if half == 2 else min(left, p["mom_cost"])
        left -= used
        result[half] = {"cost": p["mom_cost"], "paid": used, "owed": round(p["mom_cost"] - used, 2), "unknown": p["mom_unknown"]}
    have = [h for h in (1, 2) if (month, h) in periods]
    if have and all(h in result for h in have):
        cost = sum(result[h]["cost"] for h in have)
        result[0] = {"cost": cost, "paid": paid, "owed": round(cost - paid, 2), "unknown": sum(result[h]["unknown"] for h in have)}
    return result


def months_without_mom(db):
    return {r["month"] for r in db.execute("SELECT DISTINCT month FROM periods WHERE mom_cost IS NULL")}


def get_products(db, month, half):
    """half 0 = the whole month, so the two halves are added up."""
    return db.execute("""
        SELECT product, option, SUM(units) AS units, SUM(stock_cost) AS stock_cost, MIN(has_cost) AS has_cost,
               SUM(mom_units) AS mom_units, SUM(mom_cost) AS mom_cost
        FROM products WHERE month = ? AND ? IN (0, half)
        GROUP BY category, product, option ORDER BY has_cost, units DESC""", [month, half]).fetchall()
