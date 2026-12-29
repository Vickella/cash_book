"""Universal, installation-aware Cash Book Workspace provisioning under Accounting."""

import json
import frappe


def _find_accounting_parent():
    """Locate the site's Accounting workspace without creating duplicates."""
    if frappe.db.exists("Workspace", "Accounting"):
        return "Accounting"
    return frappe.db.get_value(
        "Workspace", {"module": "Accounts", "public": 1, "parent_page": ["in", ["", None]]}, "name"
    ) or ""


def _compute_sequence_id():
    """Place Cash Book immediately after Receivables and before Financial Reports."""
    rec_seq = frappe.db.get_value("Workspace", "Receivables", "sequence_id")
    fin_seq = frappe.db.get_value("Workspace", "Financial Reports", "sequence_id")
    if rec_seq is not None and fin_seq is not None and float(fin_seq) > float(rec_seq):
        return round((float(rec_seq) + float(fin_seq)) / 2.0, 3)
    if rec_seq is not None:
        return float(rec_seq) + 0.5
    return 10.25


def ensure_cash_book_workspace():
    """Idempotently create or update the Cash Book workspace as a child of Accounting."""
    if not frappe.db.exists("DocType", "Workspace"):
        return

    parent_ws = _find_accounting_parent()
    seq_id = _compute_sequence_id()

    # Remove any legacy duplicate Cash Book workspaces if renamed/duplicated
    for dup in ("Cah Book", "CashBook"):
        if frappe.db.exists("Workspace", dup):
            frappe.delete_doc("Workspace", dup, force=1, ignore_permissions=True)

    blocks = [
        {"id": "cb_hdr_qa", "type": "header", "data": {"text": '<span class="h4"><b>Quick Actions</b></span>', "col": 12}},
        {"id": "cb_sc_1", "type": "shortcut", "data": {"shortcut_name": "New Cash Book Entry", "col": 3}},
        {"id": "cb_sc_2", "type": "shortcut", "data": {"shortcut_name": "Cash Book Entries", "col": 3}},
        {"id": "cb_sc_3", "type": "shortcut", "data": {"shortcut_name": "Journal Entry", "col": 3}},
        {"id": "cb_sc_4", "type": "shortcut", "data": {"shortcut_name": "Cash Book Report", "col": 3}},
        {"id": "cb_sp_1", "type": "spacer", "data": {"col": 12}},
        {"id": "cb_hdr_rm", "type": "header", "data": {"text": '<span class="h4"><b>Cash Management &amp; Reporting</b></span>', "col": 12}},
        {"id": "cb_c_1", "type": "card", "data": {"card_name": "Cash Management", "col": 4}},
        {"id": "cb_c_2", "type": "card", "data": {"card_name": "Reports & Analytics", "col": 4}},
        {"id": "cb_c_3", "type": "card", "data": {"card_name": "Configuration", "col": 4}},
    ]
    shortcuts = [
        {"color": "Green", "doc_view": "New", "label": "New Cash Book Entry", "link_to": "Cash Book Entry", "type": "DocType"},
        {"color": "Blue", "doc_view": "List", "label": "Cash Book Entries", "link_to": "Cash Book Entry", "type": "DocType"},
        {"color": "Orange", "doc_view": "List", "label": "Journal Entry", "link_to": "Journal Entry", "type": "DocType"},
        {"color": "Grey", "label": "Cash Book Report", "link_to": "Cash Book Report", "type": "Report"},
    ]
    links = [
        {"hidden": 0, "is_query_report": 0, "label": "Cash Management", "link_count": 4, "type": "Card Break"},
        {"hidden": 0, "is_query_report": 0, "label": "Cash Book Entries", "link_to": "Cash Book Entry", "link_type": "DocType", "type": "Link"},
        {"hidden": 0, "is_query_report": 0, "label": "Cash & Bank Accounts", "link_to": "Account", "link_type": "DocType", "type": "Link"},
        {"hidden": 0, "is_query_report": 0, "label": "Modes of Payment", "link_to": "Mode of Payment", "link_type": "DocType", "type": "Link"},
        {"hidden": 0, "is_query_report": 0, "label": "Payment Entries", "link_to": "Payment Entry", "link_type": "DocType", "type": "Link"},

        {"hidden": 0, "is_query_report": 0, "label": "Reports & Analytics", "link_count": 4, "type": "Card Break"},
        {"hidden": 0, "is_query_report": 1, "label": "Cash Book Report", "link_to": "Cash Book Report", "link_type": "Report", "type": "Link"},
        {"hidden": 0, "is_query_report": 1, "label": "Expense Analysis", "link_to": "Expense Analysis", "link_type": "Report", "type": "Link"},
        {"hidden": 0, "is_query_report": 1, "label": "General Ledger", "link_to": "General Ledger", "link_type": "Report", "type": "Link"},
        {"hidden": 0, "is_query_report": 1, "label": "Trial Balance", "link_to": "Trial Balance", "link_type": "Report", "type": "Link"},

        {"hidden": 0, "is_query_report": 0, "label": "Configuration", "link_count": 2, "type": "Card Break"},
        {"hidden": 0, "is_query_report": 0, "label": "Cash Book Settings", "link_to": "Cash Book Settings", "link_type": "DocType", "type": "Link"},
        {"hidden": 0, "is_query_report": 0, "label": "Accounting Dimensions", "link_to": "Accounting Dimension", "link_type": "DocType", "type": "Link"},
    ]

    if frappe.db.exists("Workspace", "Cash Book"):
        ws = frappe.get_doc("Workspace", "Cash Book")
    else:
        ws = frappe.new_doc("Workspace")
        ws.name = "Cash Book"
        ws.label = "Cash Book"

    ws.title = "Cash Book"
    ws.module = "Cah Book"
    ws.icon = "money-coins-1"
    ws.public = 1
    ws.is_hidden = 0
    ws.parent_page = parent_ws
    ws.for_user = ""
    ws.sequence_id = seq_id
    ws.content = json.dumps(blocks)
    ws.set("shortcuts", shortcuts)
    ws.set("links", links)
    ws.save(ignore_permissions=True)
    frappe.clear_cache(doctype="Workspace")


def run_post_install_and_migrate():
    from cash_book.setup.dimensions import sync_accounting_dimensions

    sync_accounting_dimensions()
    ensure_cash_book_workspace()
