"""
03_month_end.py  -  Repeatable month-end variance pack

Usage:
    python 03_month_end.py --month 2026-03 --out outputs

Produces in --out:
    clean_ledger.csv              cleaned, mapped, posted transactions (all months; used by DuckDB)
    monthly_actuals.csv           actuals by month / cost center / category (all months)
    monthly_budget.csv            budget by month / cost center / category (all months)
    variance_<month>.xlsx         month-specific budget vs actual + vendor drilldown
    exceptions_<month>.csv        unmapped / conflicting rows for that month
    exceptions_all.csv            every exception, all months
    06_reconciliation_log.csv     row counts + dollar totals at every step
"""
import argparse
from pathlib import Path
import numpy as np
import pandas as pd

TOLERANCE = 0.01  # documented currency rounding tolerance ($)


def log_step(log, step, df, note=""):
    log.append({"step": step, "row_count": len(df),
                "amount_total": round(df["amount"].sum(), 2), "note": note})


def main(month: str, out: Path, inputs: Path):
    out.mkdir(parents=True, exist_ok=True)
    log = []

    # ---------- 1. Read ----------
    ledger = pd.read_csv(inputs / "ledger.csv", dtype={"transaction_id": str})
    budget = pd.read_excel(inputs / "budget.xlsx", dtype={"month": str})
    cc_map = pd.read_excel(inputs / "cost_center_map.xlsx")
    gl_map = pd.read_excel(inputs / "gl_map.xlsx")
    log_step(log, "01_raw_ledger", ledger)

    # ---------- 2. Standardize types + codes ----------
    ledger["posting_date"] = pd.to_datetime(ledger["posting_date"])
    ledger["amount"] = pd.to_numeric(ledger["amount"]).round(2)
    ledger["cost_center_code"] = ledger["cost_center_code"].astype(str).str.strip().str.upper()
    ledger["status"] = ledger["status"].str.strip().str.title()
    ledger["month"] = ledger["posting_date"].dt.to_period("M").astype(str)  # posting month, not invoice month

    # ---------- 3. Remove exact duplicates (repeated CSV import) ----------
    before = len(ledger)
    dup_rows = ledger[ledger.duplicated(keep="first")]
    ledger = ledger.drop_duplicates(keep="first")
    log_step(log, "02_after_exact_dedup", ledger,
             f"removed {before - len(ledger)} exact duplicate rows (${dup_rows.amount.sum():,.2f})")

    exceptions = []
    # Same ID but different content = not safe to auto-drop -> exception for review
    conflict = ledger[ledger.duplicated("transaction_id", keep=False)].copy()
    if len(conflict):
        conflict["exception_reason"] = "Conflicting duplicate transaction_id"
        exceptions.append(conflict)
        ledger = ledger.drop(conflict.index)

    # ---------- 4. Posted only (reversals are negative Posted rows -> kept) ----------
    not_posted = ledger[ledger.status != "Posted"]
    ledger = ledger[ledger.status == "Posted"]
    log_step(log, "03_posted_only", ledger,
             f"excluded {len(not_posted)} Pending/Void rows (${not_posted.amount.sum():,.2f})")

    # ---------- 5. Map cost centers + GL; unmapped -> exceptions ----------
    ledger = ledger.merge(cc_map, on="cost_center_code", how="left")
    ledger = ledger.merge(gl_map, on="gl_code", how="left")
    bad_cc = ledger.department.isna()
    bad_gl = ledger.expense_category.isna()
    unmapped = ledger[bad_cc | bad_gl].copy()
    unmapped["exception_reason"] = np.select(
        [bad_cc[bad_cc | bad_gl] & bad_gl[bad_cc | bad_gl], bad_cc[bad_cc | bad_gl]],
        ["Unmapped cost center and GL", "Unmapped cost center"], "Unmapped GL code")
    exceptions.append(unmapped)
    clean = ledger[~(bad_cc | bad_gl)].copy()
    log_step(log, "04_mapped_clean", clean, f"{len(unmapped)} unmapped rows sent to exceptions")

    exc = pd.concat(exceptions, ignore_index=True) if exceptions else pd.DataFrame()
    log_step(log, "05_exceptions", exc if len(exc) else pd.DataFrame({"amount": []}))

    # Control check: posted dollars = clean + excepted
    posted_total = log[2]["amount_total"]
    accounted = round(clean.amount.sum() + unmapped.amount.sum(), 2)
    log.append({"step": "CHECK_posted_equals_clean_plus_exceptions", "row_count": None,
                "amount_total": round(posted_total - accounted, 2),
                "note": "PASS" if abs(posted_total - accounted) <= TOLERANCE else "FAIL"})

    # ---------- 6. Aggregate + join budget (full outer) ----------
    actuals = (clean.groupby(["month", "cost_center_code", "department", "expense_category"],
                             as_index=False)["amount"].sum()
               .rename(columns={"amount": "actual_amount"}))
    budget["cost_center_code"] = budget["cost_center_code"].str.strip().str.upper()
    budget = budget.merge(cc_map[["cost_center_code", "department"]], on="cost_center_code", how="left")

    keys = ["month", "cost_center_code", "department", "expense_category"]
    var = actuals.merge(budget, on=keys, how="outer", indicator=True)
    var["actual_amount"] = var["actual_amount"].fillna(0).round(2)
    var["budget_amount"] = var["budget_amount"].fillna(0).round(2)
    var["variance_amount"] = (var.actual_amount - var.budget_amount).round(2)
    var["variance_pct"] = np.where(var.budget_amount == 0, np.nan,
                                   var.variance_amount / var.budget_amount)  # N/A when budget = 0
    var["match_status"] = var.pop("_merge").map(
        {"both": "Matched", "left_only": "Actual - no budget", "right_only": "Budget - no actual"})
    var = var.sort_values(keys).reset_index(drop=True)

    # ---------- 7. Exports ----------
    clean.to_csv(out / "clean_ledger.csv", index=False, date_format="%Y-%m-%d")
    actuals.to_csv(out / "monthly_actuals.csv", index=False)
    budget.to_csv(out / "monthly_budget.csv", index=False)
    exc.to_csv(out / "exceptions_all.csv", index=False, date_format="%Y-%m-%d")

    m_var = var[var.month == month]
    m_exc = exc[exc.month == month] if len(exc) else exc
    m_txn = clean[clean.month == month]
    if m_var.empty:
        raise SystemExit(f"No data for month {month}")

    summary = (m_var.groupby("department", as_index=False)[["actual_amount", "budget_amount", "variance_amount"]]
               .sum().sort_values("variance_amount", ascending=False))
    vendors = (m_txn.groupby(["department", "vendor"], as_index=False)["amount"].sum()
               .sort_values("amount", ascending=False).head(15))

    with pd.ExcelWriter(out / f"variance_{month}.xlsx") as xw:
        summary.to_excel(xw, "Summary", index=False)
        m_var.to_excel(xw, "Variance_Detail", index=False)
        vendors.to_excel(xw, "Top_Vendors", index=False)
        m_txn.to_excel(xw, "Transactions", index=False)
        m_exc.to_excel(xw, "Exceptions", index=False)
    m_exc.to_csv(out / f"exceptions_{month}.csv", index=False, date_format="%Y-%m-%d")

    log.append({"step": f"06_month_{month}_actual_total", "row_count": len(m_txn),
                "amount_total": round(m_var.actual_amount.sum(), 2), "note": "compare to Excel pivot + SQL"})
    log.append({"step": f"06_month_{month}_budget_total", "row_count": None,
                "amount_total": round(m_var.budget_amount.sum(), 2), "note": ""})
    pd.DataFrame(log).to_csv(out / "06_reconciliation_log.csv", index=False)

    print(pd.DataFrame(log).to_string(index=False))
    print(f"\nTop overspend lines for {month}:")
    print(m_var.nlargest(3, "variance_amount")[["department", "expense_category", "actual_amount",
                                                 "budget_amount", "variance_amount"]].to_string(index=False))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--month", required=True, help="YYYY-MM, e.g. 2026-03")
    p.add_argument("--out", default="outputs")
    p.add_argument("--inputs", default="01_inputs")
    a = p.parse_args()
    main(a.month, Path(a.out), Path(a.inputs))
