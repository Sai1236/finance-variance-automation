"""
00_generate_inputs.py
Creates the 4 synthetic input files in 01_inputs/ with intentionally difficult records.
Fixed random seed -> identical files every run.

Run:  python 00_generate_inputs.py
"""
from pathlib import Path
import numpy as np
import pandas as pd

SEED = 42
rng = np.random.default_rng(SEED)
OUT = Path(__file__).parent / "01_inputs"
OUT.mkdir(exist_ok=True)

MONTHS = pd.period_range("2026-01", "2026-06", freq="M")

# ---------------- Cost centers (6) ----------------
# CC500 = has actuals but NO budget; CC600 = has budget but ZERO actuals
cost_centers = pd.DataFrame({
    "cost_center_code": ["CC100", "CC200", "CC300", "CC400", "CC500", "CC600"],
    "department": ["Sales", "Marketing", "IT", "Operations", "HR", "Legal"],
    "owner": ["Priya Shah", "Mark Chen", "Ana Lopez", "Tom Reed", "Lisa Park", "Raj Patel"],
})

# ---------------- GL codes (8 categories) ----------------
gl_map = pd.DataFrame({
    "gl_code": [6100, 6200, 6300, 6400, 6500, 6600, 6700, 6800],
    "expense_category": ["Salaries", "Software", "Travel", "Marketing Spend",
                         "Office Supplies", "Consulting", "Utilities", "Training"],
})
# typical transaction size per category (mean amount)
cat_size = dict(zip(gl_map.gl_code, [4200, 900, 650, 1500, 120, 2800, 400, 550]))

vendors = ["Acme Corp", "Globex", "Initech", "Umbrella Co", "Stark Supplies",
           "Wayne Services", "Soylent LLC", "Hooli", "Vandelay Imports", "Wonka Ltd",
           "Cyberdyne", "Tyrell Inc"]

# ---------------- Ledger (~2,000 rows) ----------------
active_cc = ["CC100", "CC200", "CC300", "CC400", "CC500"]  # CC600 never posts
n = 1940
posting_dates = []
for _ in range(n):
    m = MONTHS[rng.integers(0, len(MONTHS))]
    day = rng.integers(1, m.days_in_month + 1)
    posting_dates.append(pd.Timestamp(m.year, m.month, day))

gl = rng.choice(gl_map.gl_code, n)
ledger = pd.DataFrame({
    "transaction_id": [f"TXN{100000 + i}" for i in range(n)],
    "posting_date": posting_dates,
    "cost_center_code": rng.choice(active_cc, n, p=[0.25, 0.22, 0.22, 0.18, 0.13]),
    "gl_code": gl,
    "vendor": rng.choice(vendors, n),
    "amount": [round(abs(rng.normal(cat_size[g], cat_size[g] * 0.35)), 2) for g in gl],
    "status": rng.choice(["Posted", "Pending", "Void"], n, p=[0.90, 0.07, 0.03]),
})
# Make IT software spend in March noticeably high (a real overspend driver to find)
mask = (ledger.cost_center_code == "CC300") & (ledger.gl_code == 6200) & \
       (ledger.posting_date.dt.month == 3)
ledger.loc[mask, "amount"] = (ledger.loc[mask, "amount"] * 2.5).round(2)

# "Names vary between systems": messy code formatting the cleaning step must fix
messy_idx = rng.choice(ledger.index, 60, replace=False)
ledger.loc[messy_idx[:30], "cost_center_code"] = ledger.loc[messy_idx[:30], "cost_center_code"].str.lower()
ledger.loc[messy_idx[30:], "cost_center_code"] = " " + ledger.loc[messy_idx[30:], "cost_center_code"] + " "

# 12 unmapped codes: 6 bad cost centers, 6 bad GL codes
unm = rng.choice(ledger.index[ledger.status == "Posted"], 12, replace=False)
ledger.loc[unm[:6], "cost_center_code"] = rng.choice(["CC999", "CC350"], 6)
ledger.loc[unm[6:], "gl_code"] = rng.choice([6999, 7100], 6)

ledger["source_file"] = "ledger_" + ledger.posting_date.dt.strftime("%Y_%m") + ".csv"

# 10 reversals: negative copy of an existing posted row, new ID, posted later same month
orig = ledger[(ledger.status == "Posted") & (ledger.posting_date.dt.day < 25)].sample(10, random_state=SEED)
rev = orig.copy()
rev["transaction_id"] = [f"REV{100000 + i}" for i in range(10)]
rev["amount"] = -rev["amount"]
rev["posting_date"] = rev["posting_date"] + pd.Timedelta(days=3)

# 20 exact duplicates (same file imported twice)
dups = ledger[ledger.status == "Posted"].sample(20, random_state=SEED + 1)

ledger = pd.concat([ledger, rev, dups], ignore_index=True)
ledger = ledger.sample(frac=1, random_state=SEED).reset_index(drop=True)  # shuffle
ledger["posting_date"] = ledger.posting_date.dt.strftime("%Y-%m-%d")
ledger.to_csv(OUT / "ledger.csv", index=False)

# ---------------- Budget ----------------
budget_cc = ["CC100", "CC200", "CC300", "CC400", "CC600"]  # no CC500 budget
rows = []
for m in MONTHS:
    for cc in budget_cc:
        for g, cat in zip(gl_map.gl_code, gl_map.expense_category):
            base = cat_size[g] * 7  # ~7 txns per cc/cat/month
            rows.append([str(m), cc, cat, round(base * rng.uniform(0.85, 1.15), -2)])
budget = pd.DataFrame(rows, columns=["month", "cost_center_code", "expense_category", "budget_amount"])
# Budget = 0 test case: Training has no budget for Operations
budget.loc[(budget.cost_center_code == "CC400") & (budget.expense_category == "Training"), "budget_amount"] = 0
budget.to_excel(OUT / "budget.xlsx", index=False)

cost_centers.to_excel(OUT / "cost_center_map.xlsx", index=False)
gl_map.to_excel(OUT / "gl_map.xlsx", index=False)

print(f"ledger.csv rows: {len(ledger)}  (incl. 20 duplicates, 10 reversals, 12 unmapped)")
print(f"budget.xlsx rows: {len(budget)}")
print(f"Files written to {OUT}")
