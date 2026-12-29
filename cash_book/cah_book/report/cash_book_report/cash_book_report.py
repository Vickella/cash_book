"""Authoritative General Ledger-backed Cash Book Report with multi-view & dynamic dimensions."""

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate


def _get_site_dimensions():
    dims = []
    if frappe.db.exists("DocType", "Accounting Dimension"):
        for d in frappe.get_all(
            "Accounting Dimension",
            filters={"disabled": 0},
            fields=["fieldname", "label", "document_type"],
            order_by="creation asc",
        ):
            if d.fieldname and frappe.db.has_column("GL Entry", d.fieldname):
                dims.append(d)
    return dims


def execute(filters=None):
    filters = frappe._dict(filters or {})
    company = filters.get("company") or frappe.db.get_single_value("Global Defaults", "default_company")
    if not company:
        company = frappe.db.get_value("Company", {"is_group": 0}, "name")
    from_date = getdate(filters.get("from_date") or nowdate())
    to_date = getdate(filters.get("to_date") or nowdate())
    view_mode = filters.get("view_mode") or "Detailed Cash Book"
    dims = _get_site_dimensions()

    # Eligible Cash & Bank accounts
    acc_conds = ["company = %(company)s", "account_type IN ('Cash', 'Bank')", "is_group = 0"]
    acc_params = {"company": company}
    if filters.get("account"):
        acc_conds.append("name = %(account)s")
        acc_params["account"] = filters.account
    if filters.get("currency"):
        acc_conds.append("account_currency = %(currency)s")
        acc_params["currency"] = filters.currency

    cash_accounts = frappe.db.sql(
        f"SELECT name, account_currency FROM `tabAccount` WHERE {' AND '.join(acc_conds)}",
        acc_params,
        as_dict=True,
    )
    if not cash_accounts:
        return [], [], None, None, []

    acc_names = [a.name for a in cash_accounts]
    dim_conds = []
    dim_params = {
        "company": company,
        "accounts": tuple(acc_names),
        "from_date": from_date,
        "to_date": to_date,
    }
    for f_key in ("cost_center", "project", "voucher_type"):
        if filters.get(f_key):
            dim_conds.append(f"gl.{f_key} = %({f_key})s")
            dim_params[f_key] = filters.get(f_key)
    for d in dims:
        if filters.get(d.fieldname):
            dim_conds.append(f"gl.{d.fieldname} = %({d.fieldname})s")
            dim_params[d.fieldname] = filters.get(d.fieldname)
    if filters.get("party"):
        dim_conds.append("gl.party = %(party)s")
        dim_params["party"] = filters.get("party")

    dim_sql = (" AND " + " AND ".join(dim_conds)) if dim_conds else ""
    has_dim_filter = bool(dim_conds)

    # Opening Balance before from_date (only true cash balance when not dimension-filtered)
    opening_rows = frappe.db.sql(
        f"""
        SELECT gl.account, SUM(gl.debit - gl.credit) AS bal
        FROM `tabGL Entry` gl
        WHERE gl.company = %(company)s
          AND gl.is_cancelled = 0
          AND gl.account IN %(accounts)s
          AND gl.posting_date < %(from_date)s
          {dim_sql}
        GROUP BY gl.account
        """,
        dim_params,
        as_dict=True,
    )
    opening_by_acc = {r.account: flt(r.bal) for r in opening_rows}
    total_opening = sum(opening_by_acc.values())

    dim_select = ", ".join(f"gl.{d.fieldname}" for d in dims)
    dim_select_sql = f", {dim_select}" if dim_select else ""

    txns = frappe.db.sql(
        f"""
        SELECT gl.posting_date, gl.voucher_type, gl.voucher_no, gl.remarks,
               gl.party_type, gl.party, gl.account, gl.account_currency,
               gl.debit AS receipts, gl.credit AS payments,
               gl.cost_center, gl.project, gl.creation
               {dim_select_sql}
        FROM `tabGL Entry` gl
        WHERE gl.company = %(company)s
          AND gl.is_cancelled = 0
          AND gl.account IN %(accounts)s
          AND gl.posting_date BETWEEN %(from_date)s AND %(to_date)s
          {dim_sql}
        ORDER BY gl.posting_date ASC, gl.creation ASC, gl.name ASC
        """,
        dim_params,
        as_dict=True,
    )

    total_receipts = sum(flt(r.receipts) for r in txns)
    total_payments = sum(flt(r.payments) for r in txns)
    closing_balance = flt(total_opening + total_receipts - total_payments, 2)

    currency = filters.get("currency") or frappe.get_cached_value("Company", company, "default_currency")
    summary_label = _("Attributed Net Movement") if has_dim_filter else _("Closing Balance (GL)")
    report_summary = [
        {"value": flt(total_opening, 2), "label": _("Opening Balance"), "datatype": "Currency", "currency": currency},
        {"value": flt(total_receipts, 2), "label": _("Total Receipts"), "datatype": "Currency", "currency": currency, "indicator": "Green"},
        {"value": flt(total_payments, 2), "label": _("Total Payments"), "datatype": "Currency", "currency": currency, "indicator": "Red"},
        {"value": closing_balance, "label": summary_label, "datatype": "Currency", "currency": currency, "indicator": "Blue"},
    ]

    if view_mode == "Detailed Cash Book":
        columns = [
            {"label": _("Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 95},
            {"label": _("Voucher Type"), "fieldname": "voucher_type", "fieldtype": "Data", "width": 120},
            {"label": _("Voucher Number"), "fieldname": "voucher_no", "fieldtype": "Dynamic Link", "options": "voucher_type", "width": 150},
            {"label": _("Account"), "fieldname": "account", "fieldtype": "Link", "options": "Account", "width": 160},
            {"label": _("Party"), "fieldname": "party", "fieldtype": "Data", "width": 130},
            {"label": _("Description"), "fieldname": "remarks", "fieldtype": "Data", "width": 180},
            {"label": _("Receipts"), "fieldname": "receipts", "fieldtype": "Currency", "options": "account_currency", "width": 115},
            {"label": _("Payments"), "fieldname": "payments", "fieldtype": "Currency", "options": "account_currency", "width": 115},
            {"label": _("Balance"), "fieldname": "balance", "fieldtype": "Currency", "options": "account_currency", "width": 125},
            {"label": _("Cost Center"), "fieldname": "cost_center", "fieldtype": "Link", "options": "Cost Center", "width": 120},
            {"label": _("Project"), "fieldname": "project", "fieldtype": "Link", "options": "Project", "width": 110},
        ]
        for d in dims:
            columns.append({"label": _(d.label or d.document_type), "fieldname": d.fieldname, "fieldtype": "Link", "options": d.document_type, "width": 120})

        running = flt(total_opening)
        data = []
        for r in txns:
            running += flt(r.receipts) - flt(r.payments)
            r["balance"] = flt(running, 2)
            data.append(r)
        return columns, data, None, None, report_summary

    # Summary Views
    group_map = {
        "Daily Summary": ("posting_date", _("Date"), "Date"),
        "Monthly Summary": ("month_key", _("Month"), "Data"),
        "Summary by Account": ("account", _("Account"), "Link"),
        "Summary by Branch": ("branch", _("Branch"), "Link"),
        "Summary by Business Unit": ("business_unit", _("Business Unit"), "Link"),
        "Summary by Resource": ("resource", _("Resource"), "Link"),
    }
    g_field, g_label, g_type = group_map.get(view_mode, ("account", _("Account"), "Link"))
    columns = [
        {"label": g_label, "fieldname": "group_key", "fieldtype": g_type, "width": 180},
        {"label": _("Opening Balance"), "fieldname": "opening", "fieldtype": "Currency", "width": 135},
        {"label": _("Receipts"), "fieldname": "receipts", "fieldtype": "Currency", "width": 135},
        {"label": _("Payments"), "fieldname": "payments", "fieldtype": "Currency", "width": 135},
        {"label": _("Net / Closing"), "fieldname": "closing", "fieldtype": "Currency", "width": 140},
    ]
    buckets = {}
    if view_mode == "Summary by Account":
        for acc, ob in opening_by_acc.items():
            buckets[acc] = {"group_key": acc, "opening": ob, "receipts": 0.0, "payments": 0.0}
    for r in txns:
        if view_mode == "Monthly Summary":
            key = str(r.posting_date)[:7]
        else:
            key = r.get(g_field) or _("(Unallocated)")
        b = buckets.setdefault(key, {"group_key": key, "opening": opening_by_acc.get(key, 0.0) if view_mode == "Summary by Account" else 0.0, "receipts": 0.0, "payments": 0.0})
        b["receipts"] += flt(r.receipts)
        b["payments"] += flt(r.payments)
    data = []
    for b in buckets.values():
        b["closing"] = flt(b["opening"] + b["receipts"] - b["payments"], 2)
        data.append(b)
    return columns, data, None, None, report_summary
