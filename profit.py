import pandas as pd  
import os
import glob

def find_file(pattern):
    matches = sorted(glob.glob(pattern))   # every file whose name fits the pattern, A->Z
    if not matches:
        raise FileNotFoundError(f"No file matches {pattern}")
    return matches[-1]                     # last = latest end date in the name

today = pd.Timestamp.now()                      
if today.day < 10:
    MONTH = str(today.to_period("M") - 1)    
else:
    MONTH = str(today.to_period("M"))         
PREV = str(pd.Period(MONTH) - 1)
RUN_DATE = today.strftime("%Y-%m-%d")
M = MONTH.replace("-", "")   # "2026-12" -> "202612", the way Shopee writes dates
P = PREV.replace("-", "")

income = pd.read_excel(find_file(f"data/Income*{M}??_*.xlsx"), sheet_name="Income", header=5)
income = income[income["หมายเลขคำสั่งซื้อ"].notna()] 

prev_orders = pd.read_excel(find_file(f"data/Order.all.{P}??_*.xlsx"), dtype={"หมายเลขคำสั่งซื้อ": str})
this_orders = pd.read_excel(find_file(f"data/Order.all.{M}??_*.xlsx"), dtype={"หมายเลขคำสั่งซื้อ": str})
orders = pd.concat([prev_orders, this_orders])

order_ids = set(orders["หมายเลขคำสั่งซื้อ"])  
matched = income["หมายเลขคำสั่งซื้อ"].astype(str).isin(order_ids).sum()
print(matched, "of", len(income), "payouts matched")

paid = orders[orders["หมายเลขคำสั่งซื้อ"].isin(set(income["หมายเลขคำสั่งซื้อ"].astype(str)))].copy()

tabs = pd.read_excel("data/master_product.xlsx", sheet_name=None)

cost = {}
packing = {}
for name, tab in tabs.items():
    if name.startswith("_"):
        continue
    for _, row in tab.iterrows():
        if pd.notna(row["cost"]):
            option = "" if pd.isna(row["option"]) else str(row["option"]).strip()
            key = (str(row["title"]).strip(), option)
            cost[key] = row["cost"]
            packing[key] = 0 if pd.isna(row["packing_cost"]) else row["packing_cost"]

def key_of(title, option):
    return (str(title).strip(), "" if pd.isna(option) else str(option).strip())

keys = [key_of(t, o) for t, o in zip(paid["ชื่อสินค้า"], paid["ชื่อตัวเลือก"])]
paid["cost"] = [cost.get(k) for k in keys]
paid["packing"] = [packing.get(k) for k in keys]
paid["line_cost"] = paid["cost"] * paid["จำนวน"]          
paid["line_packing"] = paid["packing"] * paid["จำนวน"]

per_order = paid.groupby("หมายเลขคำสั่งซื้อ").agg(
    cost=("line_cost", "sum"),
    packing=("line_packing", "sum"),
    all_known=("cost", lambda c: c.notna().all()), 
).reset_index()

money = income[["หมายเลขคำสั่งซื้อ", "จำนวนเงินทั้งหมดที่โอนแล้ว (฿)",
                "สินค้าราคาปกติ", "จำนวนเงินที่ทำการคืนให้ผู้ซื้อ"]].copy()
money.columns = ["หมายเลขคำสั่งซื้อ", "transferred", "list_price", "refund"]
money["หมายเลขคำสั่งซื้อ"] = money["หมายเลขคำสั่งซื้อ"].astype(str)
money["revenue"] = money["list_price"] + money["refund"]  

result = money.merge(per_order, on="หมายเลขคำสั่งซื้อ")
returned = result["transferred"] <= 0                
result.loc[returned, ["cost", "packing"]] = 0        
result["profit"] = result["transferred"] - result["cost"] - result["packing"]

known = result[result["all_known"]]

revenue = known["revenue"].sum()
transferred = known["transferred"].sum()
stock_cost = known["cost"].sum()
packing = known["packing"].sum()
total_cost = stock_cost + packing
profit = known["profit"].sum()

print(len(known), "of", len(result), "orders fully costed")
print("revenue:", revenue)
print("shopee fees:", revenue - transferred)
print("transferred:", transferred)
print("stock cost:", stock_cost)
print("packing:", packing)
print("total cost:", total_cost)
print("profit:", profit)
print("margin on payout: %.1f%%" % (profit / transferred * 100))
print("margin on revenue: %.1f%%" % (profit / revenue * 100))

os.makedirs("output", exist_ok=True)

summary = pd.DataFrame([{
    "month": MONTH,
    "orders_paid": len(result),
    "orders_costed": len(known),
    "revenue": revenue,
    "shopee_fees": revenue - transferred,
    "transferred": transferred,
    "stock_cost": stock_cost,
    "packing": packing,
    "total_cost": total_cost,
    "profit": profit,
    "margin_payout_%": round(profit / transferred * 100, 1),
    "margin_revenue_%": round(profit / revenue * 100, 1),
}])

with pd.ExcelWriter(f"output/report_{MONTH}_run{RUN_DATE}.xlsx") as writer:
    summary.to_excel(writer, sheet_name="Summary", index=False)
    result.to_excel(writer, sheet_name="Orders", index=False)