"""BLOCK 3 of 3: THE WEB PAGE. Run: python3 app.py   then open http://127.0.0.1:8000"""
import calendar
import math
import os
import re
import threading
import webbrowser
from contextlib import closing
from datetime import date
from pathlib import Path

from flask import Flask, abort, redirect, render_template, request, url_for

import db as store
from profit import FileProblem, calculate_months, dated_files, halves_in, months_in, remove_old_files, save_report

HERE = Path(__file__).parent
DATA = HERE / "data"
DB = DATA / "history.db"
OUTPUT = HERE / "output"
PANELS = ("mom", "ads", "spending", "products")     # the buttons under the numbers

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 300 * 1024 * 1024
app.config["TRUSTED_HOSTS"] = ["127.0.0.1", "localhost"]


@app.before_request
def block_other_sites():
    """Only this page may change data, not some other website open in the browser."""
    origin = request.headers.get("Origin")
    if request.method == "POST" and origin and origin != request.host_url.rstrip("/"):
        abort(403)


# ---------- Showing the page ----------

def month_name(month):
    return date.fromisoformat(month + "-01").strftime("%b %Y")       # "2026-12" -> "Dec 2026"


def chosen():
    """Which month, half and panel the page is on, from the address or the form. half 0 = whole month."""
    month = request.values.get("month", "")
    month = month if re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", month) else None
    half = request.values.get("half", type=int)
    panel = request.values.get("panel")
    return month, half if half in (1, 2) else 0, panel if panel in PANELS else None


def show(error=None):
    month, half, panel = chosen()
    with closing(store.connect(DB)) as db:
        periods = store.get_periods(db)
        if month is None:                    # nothing chosen yet: open the newest period we have
            month = next(iter(periods), (date.today().isoformat()[:7],))[0]
        year = int(month[:4])
        last_day = calendar.monthrange(year, int(month[5:]))[1]
        first, middle, last = f"{month}-01", f"{month}-15", f"{month}-{last_day}"
        start, end = [(first, last), (first, middle), (f"{month}-16", last)][half]
        total = store.whole_month(periods, month, last, *(store.log_total(db, kind, first, last) for kind in ("ads", "spending")))
        payments = store.get_mom_payments(db, month)
        views = {0: total, 1: periods.get((month, 1)), 2: periods.get((month, 2))}
        return render_template(
            "index.html", error=error, month=month, half=half, panel=panel, year=year, start=start, end=end,
            periods=periods, views=views, current=views[half], title=month_name(month), last_day=last_day,
            months=[(f"{year}-{i:02}", calendar.month_abbr[i]) for i in range(1, 13)],
            ads=store.log_total(db, "ads", start, end), spending=store.log_total(db, "spending", start, end),
            mom=store.pay_mom(periods, month, sum(p["amount"] for p in payments)).get(half), payments=payments, today=date.today().isoformat(),
            log=store.get_log(db, panel, start, end) if panel in ("ads", "spending") else [],
            log_day=min(max(date.today().isoformat(), start), end),
            products=store.get_products(db, month, half))


def go(month, half, panel=None):
    return redirect(url_for("home", month=month, half=half, panel=panel))


@app.get("/")
def home():
    return show()


# ---------- Adding files ----------

def clean_name(name):
    """Return the name to save a file under, or None if it isn't a file we use."""
    name = re.sub(r"\s*\(\d+\)(?=\.xlsx$)", "", os.path.basename(name))   # "x (1).xlsx" -> "x.xlsx"
    if re.fullmatch(r"(Income.*|Order\.all)\.\d{8}_\d{8}\.xlsx", name):
        return name
    if re.fullmatch(r"master_product.*\.xlsx", name):
        return "master_product.xlsx"
    return None


def months_to_calculate(names):
    """The months in the new income files, plus months whose orders just arrived.
    Only a new master sheet = the newest month, so old months keep their old costs."""
    have_income = {m for f in dated_files(str(DATA), "Income") for m in months_in(f)}
    months = set()
    for name in names:
        if name.startswith("Income"):
            months |= set(months_in(name))
        elif name.startswith("Order"):
            for m in months_in(name):
                year, number = int(m[:4]), int(m[5:])
                following = f"{year + number // 12}-{number % 12 + 1:02}"   # late orders are paid the month after
                months |= {m, following} & have_income
    return months or None


@app.post("/upload")
def upload():
    """Save the dropped files, calculate every month they affect, store the results."""
    files = [f for f in request.files.getlist("files") if f.filename]
    names = [clean_name(f.filename) for f in files]
    wrong = [f.filename for f, name in zip(files, names) if name is None]
    if not files or wrong:
        return show("Nothing was added. I don't recognise: " + ", ".join(wrong) if wrong else "No files were chosen."), 400
    try:                                     # check the dates before saving anything
        for n in names:
            if n.startswith("Income"):
                halves_in(n)
    except (FileProblem, ValueError) as problem:
        return show(f"{problem}. Nothing was added."), 400

    for f, name in zip(files, names):
        f.save(DATA / name)
    try:
        done, problems = calculate_months(str(DATA), months_to_calculate(names))
    except FileProblem as problem:
        return show(f"{problem}. The files you dropped are saved, so add or fix just that one."), 400
    except Exception as problem:             # e.g. Shopee renamed a column
        app.logger.exception("calculation failed")
        return show(f"Couldn't read the files ({type(problem).__name__}: {problem}). Saved months haven't changed."), 400

    with closing(store.connect(DB)) as db:
        for summary, by_product, result in done:
            store.save_period(db, summary, by_product)
            save_report(summary, by_product, result, str(OUTPUT))
    try:
        remove_old_files(str(DATA))          # only after the new results are safely saved
    except Exception:                        # a failed cleanup must not hide the result
        app.logger.exception("cleanup failed")
    if problems:
        return show("Some months were skipped: " + ", ".join(problems) + ". Add the missing files."), 400
    return go(done[-1][0]["month"] if done else None, 0)


# ---------- Ads and spending logs ----------

def amount_from(text):
    """'1,200' -> 1200.0, or None if it isn't a sensible amount."""
    try:
        amount = float(text.replace(",", ""))
    except ValueError:
        return None
    return amount if math.isfinite(amount) and amount > 0 else None


@app.post("/log")
def add_to_log():
    """Log one amount on the day it happened, then show the period that day belongs to."""
    kind, item, amount = request.form.get("panel"), request.form.get("item", "").strip(), amount_from(request.form.get("amount", ""))
    if kind not in ("ads", "spending", "mom"):
        abort(400)
    try:
        day = date.fromisoformat(request.form.get("day", "")).isoformat()
    except ValueError:
        return show("Pick a date."), 400
    if amount is None:
        return show("Enter an amount above 0."), 400
    if kind == "spending" and not item:
        return show("Enter what you bought."), 400
    month, half, _ = chosen()
    if kind == "mom":                        # a payment counts for the month on screen, whatever day it was paid
        if month is None:
            abort(400)
        with closing(store.connect(DB)) as db:
            store.add_mom_payment(db, month, day, item, amount)
        return go(month, half, kind)
    with closing(store.connect(DB)) as db:
        store.add_log(db, kind, day, item, amount)
    return go(day[:7], 0 if half == 0 else 1 if int(day[8:]) <= 15 else 2, kind)


@app.post("/log/delete")
def delete_from_log():
    with closing(store.connect(DB)) as db:
        delete = store.delete_mom_payment if chosen()[2] == "mom" else store.delete_log
        delete(db, request.form.get("id"))
    return go(*chosen())


def fill_in_mom():
    """Months saved before the "Pay mom" button: work it out from the files still in the data folder."""
    with closing(store.connect(DB)) as db:
        missing = store.months_without_mom(db) & {m for f in dated_files(str(DATA), "Income") for m in months_in(f)}
        if missing:
            print("Working out what you owe mom for older months...")
            for summary, by_product, _ in calculate_months(str(DATA), missing)[0]:
                store.save_period(db, summary, by_product)


DATA.mkdir(exist_ok=True)

if __name__ == "__main__":
    try:
        fill_in_mom()
    except Exception:                        # the page must still open
        app.logger.exception("could not work out older months")
    threading.Timer(1, webbrowser.open, ["http://127.0.0.1:8000"]).start()
    app.run(host="127.0.0.1", port=8000)     # 127.0.0.1 = only this computer can open it
