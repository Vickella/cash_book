"""GL-backed Expense Analysis & Unallocated Expense Exception Report with dynamic dimensions."""

import frappe
from frappe import _
from frappe.utils import flt, getdate, nowdate


def _get_site_dimensions():
    if not frappe.db.exists("DocType", "Accounting Dimension"):
        return []
    return [
        d for d in frappe.get_all(
            "Accounting Dimension",
            filters={"disabled": 0},
            fields=["fieldname", "label", "document_type"],
            order_by="creation asc",
        )
        if d.fieldname and frappe.db.has_column("GL Entry", d.fieldname)
    ]


def execute(filters=None):
    filters = frappe._dict(filters or {})
    company = filters.get("company") or frappe.db.get_single_value("Global Defaults", "default_company")
    if not company:
        company = frappe.db.get_value("Company", {"is_group": 0}, "name")
    from_date = getdate(filters.get("from_date") or nowdate())
    to_date = getdate(filters.get("to_date") or nowdate())
    view_mode = filters.get("view_mode") or "Detailed Expenses"
    dims = _get_site_dimensions()

    conds = [
        "gl.company = %(company)s",
        "gl.is_cancelled = 0",
        "acc.root_type = 'Expense'",
        "gl.posting_date BETWEEN %(from_date)s AND %(to_date)s",
    ]
    params = {"company": company, "from_date": from_date, "to_date": to_date}
    for f_key in ("account", "cost_center", "project", "voucher_type"):
        if filters.get(f_key):
            conds.append(f"gl.{f_key} = %({f_key})s")
            params[f_key] = filters.get(f_key)
    for d in dims:
        if filters.get(d.fieldname):
            conds.append(f"gl.{d.fieldname} = %({d.fieldname})s")
            params[d.fieldname] = filters.get(d.fieldname)

    if view_mode == "Unallocated Expenses":
        if any(d.fieldname == "resource" for d in dims):
            conds.append("IFNULL(gl.resource, '') = ''")
        elif any(d.fieldname == "branch" for d in dims):
            conds.append("IFNULL(gl.branch, '') = ''")
        else:
            conds.append("IFNULL(gl.cost_center, '') = ''")

    dim_select = ", ".join(f"gl.{d.fieldname}" for d in dims)
    dim_select_sql = f", {dim_select}" if dim_select else ""

    rows = frappe.db.sql(
        f"""
        SELECT gl.posting_date, gl.voucher_type, gl.voucher_no, gl.account,
               (gl.debit - gl.credit) AS net_expense,
               gl.cost_center, gl.project, gl.remarks
               {dim_select_sql}
        FROM `tabGL Entry` gl
        INNER JOIN `tabAccount` acc ON acc.name = gl.account
        WHERE {" AND ".join(conds)}
        ORDER BY gl.posting_date DESC, gl.creation DESC
        """,
        params,
        as_dict=True,
    )

    if view_mode in ("Detailed Expenses", "Unallocated Expenses"):
        columns = [
            {"label": _("Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 95},
            {"label": _("Voucher Type"), "fieldname": "voucher_type", "fieldtype": "Data", "width": 120},
            {"label": _("Voucher Number"), "fieldname": "voucher_no", "fieldtype": "Dynamic Link", "options": "voucher_type", "width": 150},
            {"label": _("Expense Account"), "fieldname": "account", "fieldtype": "Link", "options": "Account", "width": 180},
            {"label": _("Net Expense"), "fieldname": "net_expense", "fieldtype": "Currency", "width": 125},
            {"label": _("Cost Center"), "fieldname": "cost_center", "fieldtype": "Link", "options": "Cost Center", "width": 120},
            {"label": _("Project"), "fieldname": "project", "fieldtype": "Link", "options": "Project", "width": 110},
        ]
        for d in dims:
            columns.append({"label": _(d.label or d.document_type), "fieldname": d.fieldname, "fieldtype": "Link", "options": d.document_type, "width": 120})
        columns.append({"label": _("Remarks"), "fieldname": "remarks", "fieldtype": "Data", "width": 180})
        return columns, rows

    group_map = {
        "Summary by Resource": ("resource", _("Resource"), "Link"),
        "Summary by Branch": ("branch", _("Branch"), "Link"),
        "Summary by Business Unit": ("business_unit", _("Business Unit"), "Link"),
        "Summary by Account": ("account", _("Expense Account"), "Link"),
    }
    g_field, g_label, g_type = group_map.get(view_mode, ("account", _("Expense Account"), "Link"))
    columns = [
        {"label": g_label, "fieldname": "group_key", "fieldtype": g_type, "width": 200},
        {"label": _("Entries"), "fieldname": "entry_count", "fieldtype": "Int", "width": 90},
        {"label": _("Total Expense"), "fieldname": "net_expense", "fieldtype": "Currency", "width": 140},
    ]
    buckets = {}
    for r in rows:
        key = r.get(g_field) or _("(Unallocated)")
        b = buckets.setdefault(key, {"group_key": key, "entry_count": 0, "net_expense": 0.0})
        b["entry_count"] += 1
        b["net_expense"] += flt(r.net_expense)
    return columns, sorted(buckets.values(), key=lambda x: -x["net_expense"])
