"""Authoritative General Ledger-backed Cash Book Report with split-transaction dimensional attribution."""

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


def _attribute_split_vouchers(txns, cash_account_set, dims):
    """Proportionally attribute Cash/Bank movements across counter-line dimensions for split Journal Entries."""
    je_vouchers = list({r.voucher_no for r in txns if r.voucher_type == "Journal Entry" and r.voucher_no})
    if not je_vouchers:
        return txns

    dim_fields = ["cost_center", "project"] + [d.fieldname for d in dims]
    dim_select = ", ".join(f"gl.{f}" for f in dim_fields)
    counter_rows = frappe.db.sql(
        f"""
        SELECT gl.voucher_no, gl.account, ABS(gl.debit - gl.credit) AS amt, {dim_select}
        FROM `tabGL Entry` gl
        WHERE gl.voucher_type = 'Journal Entry'
          AND gl.voucher_no IN %(vouchers)s
          AND gl.is_cancelled = 0
          AND gl.account NOT IN %(cash_accs)s
        """,
        {"vouchers": tuple(je_vouchers), "cash_accs": tuple(cash_account_set)},
        as_dict=True,
    )
    by_voucher = {}
    for cr in counter_rows:
        by_voucher.setdefault(cr.voucher_no, []).append(cr)

    attributed = []
    for r in txns:
        if r.voucher_type != "Journal Entry" or len(by_voucher.get(r.voucher_no, [])) <= 1:
            attributed.append(r)
            continue

        crows = by_voucher[r.voucher_no]
        total_counter = sum(flt(c.amt) for c in crows)
        if total_counter <= 0:
            attributed.append(r)
            continue

        rem_rec = flt(r.receipts)
        rem_pay = flt(r.payments)
        for idx, cr in enumerate(crows):
            ratio = flt(cr.amt) / total_counter
            part = dict(r)
            if idx == len(crows) - 1:
                part["receipts"] = flt(rem_rec, 2)
                part["payments"] = flt(rem_pay, 2)
            else:
                part["receipts"] = flt(flt(r.receipts) * ratio, 2)
                part["payments"] = flt(flt(r.payments) * ratio, 2)
                rem_rec -= part["receipts"]
                rem_pay -= part["payments"]
            for df in dim_fields:
                if cr.get(df):
                    part[df] = cr.get(df)
            attributed.append(frappe._dict(part))
    return attributed


def execute(filters=None):
    filters = frappe._dict(filters or {})
    company = filters.get("company") or frappe.db.get_single_value("Global Defaults", "default_company")
    if not company:
        company = frappe.db.get_value("Company", {"is_group": 0}, "name")
    from_date = getdate(filters.get("from_date") or nowdate())
    to_date = getdate(filters.get("to_date") or nowdate())
    view_mode = filters.get("view_mode") or "Detailed Cash Book"
    dims = _get_site_dimensions()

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
    cash_account_set = set(acc_names)
    dim_filter_keys = ["cost_center", "project"] + [d.fieldname for d in dims]
    active_dim_filters = {k: filters.get(k) for k in dim_filter_keys if filters.get(k)}

    base_conds = ["gl.company = %(company)s", "gl.is_cancelled = 0", "gl.account IN %(accounts)s"]
    base_params = {"company": company, "accounts": tuple(acc_names), "from_date": from_date, "to_date": to_date}
    if filters.get("voucher_type"):
        base_conds.append("gl.voucher_type = %(voucher_type)s")
        base_params["voucher_type"] = filters.voucher_type
    if filters.get("party"):
        base_conds.append("gl.party = %(party)s")
        base_params["party"] = filters.party

    # Opening balance (unfiltered by split dimensions for GL accuracy; filtered if no split dims)
    opening_rows = frappe.db.sql(
        f"""
        SELECT gl.account, SUM(gl.debit - gl.credit) AS bal
        FROM `tabGL Entry` gl
        WHERE {' AND '.join(base_conds)} AND gl.posting_date < %(from_date)s
        GROUP BY gl.account
        """,
        base_params,
        as_dict=True,
    )
    opening_by_acc = {r.account: flt(r.bal) for r in opening_rows}
    total_opening = 0.0 if active_dim_filters else sum(opening_by_acc.values())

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
        WHERE {' AND '.join(base_conds)} AND gl.posting_date BETWEEN %(from_date)s AND %(to_date)s
        ORDER BY gl.posting_date ASC, gl.creation ASC, gl.name ASC
        """,
        base_params,
        as_dict=True,
    )

    is_dim_view = view_mode in (
        "Summary by Branch", "Summary by Business Unit", "Summary by Mine",
        "Summary by Resource", "Summary by Cost Center", "Summary by Project",
    )
    if active_dim_filters or is_dim_view:
        txns = _attribute_split_vouchers(txns, cash_account_set, dims)
        for k, v in active_dim_filters.items():
            txns = [r for r in txns if r.get(k) == v]

    total_receipts = sum(flt(r.receipts) for r in txns)
    total_payments = sum(flt(r.payments) for r in txns)
    closing_balance = flt(total_opening + total_receipts - total_payments, 2)

    currency = filters.get("currency") or frappe.get_cached_value("Company", company, "default_currency")
    summary_label = _("Attributed Net Movement") if active_dim_filters else _("Closing Balance (GL)")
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

    group_map = {
        "Daily Summary": ("posting_date", _("Date"), "Date"),
        "Weekly Summary": ("week_key", _("Week"), "Data"),
        "Monthly Summary": ("month_key", _("Month"), "Data"),
        "Summary by Account": ("account", _("Account"), "Link"),
        "Summary by Branch": ("branch", _("Branch"), "Link"),
        "Summary by Business Unit": ("business_unit", _("Business Unit"), "Link"),
        "Summary by Mine": ("mine", _("Mine"), "Link"),
        "Summary by Resource": ("resource", _("Resource"), "Link"),
        "Summary by Cost Center": ("cost_center", _("Cost Center"), "Link"),
        "Summary by Project": ("project", _("Project"), "Link"),
    }
    g_field, g_label, g_type = group_map.get(view_mode, ("account", _("Account"), "Link"))
    columns = [
        {"label": g_label, "fieldname": "group_key", "fieldtype": g_type, "width": 190},
        {"label": _("Opening Balance"), "fieldname": "opening", "fieldtype": "Currency", "width": 135},
        {"label": _("Receipts"), "fieldname": "receipts", "fieldtype": "Currency", "width": 135},
        {"label": _("Payments"), "fieldname": "payments", "fieldtype": "Currency", "width": 135},
        {"label": _("Net / Closing"), "fieldname": "closing", "fieldtype": "Currency", "width": 140},
    ]
    buckets = {}
    if view_mode == "Summary by Account" and not active_dim_filters:
        for acc, ob in opening_by_acc.items():
            buckets[acc] = {"group_key": acc, "opening": ob, "receipts": 0.0, "payments": 0.0}
    for r in txns:
        if view_mode == "Monthly Summary":
            key = str(r.posting_date)[:7]
        elif view_mode == "Weekly Summary":
            iso = getdate(r.posting_date).isocalendar()
            key = f"{iso[0]}-W{iso[1]:02d}"
        else:
            key = r.get(g_field) or _("(Unallocated)")
        b = buckets.setdefault(
            key,
            {"group_key": key, "opening": opening_by_acc.get(key, 0.0) if (view_mode == "Summary by Account" and not active_dim_filters) else 0.0, "receipts": 0.0, "payments": 0.0},
        )
        b["receipts"] += flt(r.receipts)
        b["payments"] += flt(r.payments)
    data = []
    for b in buckets.values():
        b["closing"] = flt(b["opening"] + b["receipts"] - b["payments"], 2)
        data.append(b)
    return columns, data, None, None, report_summary
