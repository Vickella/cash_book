"""Dynamic, installation-aware Accounting Dimension sync for Cash Book."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


def get_active_accounting_dimensions():
    """Return active ERPNext Accounting Dimensions configured on this site."""
    if not frappe.db.exists("DocType", "Accounting Dimension"):
        return []
    return frappe.get_all(
        "Accounting Dimension",
        filters={"disabled": 0},
        fields=["name", "document_type", "fieldname", "label"],
        order_by="creation asc",
    )


def sync_accounting_dimensions():
    """Idempotently add configured site Accounting Dimensions to Cash Book Entry and Cash Book Account.

    Remains completely independent of VerityMine: only dimensions actually registered
    in ERPNext Accounting Dimension on the current site are added.
    """
    dims = get_active_accounting_dimensions()
    if not dims:
        return

    entry_fields = [
        {
            "fieldname": "cb_dimensions_section",
            "label": "Accounting Dimensions",
            "fieldtype": "Section Break",
            "insert_after": "project",
            "collapsible": 0,
        }
    ]
    row_fields = []
    mid = (len(dims) + 1) // 2
    prev_entry = "cb_dimensions_section"
    prev_row = "project"

    for idx, dim in enumerate(dims):
        fn = dim.fieldname
        dt = dim.document_type
        lbl = dim.label or dt
        if not fn or not dt or not frappe.db.exists("DocType", dt):
            continue
        if idx == mid and len(dims) > 1:
            entry_fields.append(
                {
                    "fieldname": "cb_dimensions_col",
                    "fieldtype": "Column Break",
                    "insert_after": prev_entry,
                }
            )
            prev_entry = "cb_dimensions_col"

        entry_fields.append(
            {
                "fieldname": fn,
                "label": lbl,
                "fieldtype": "Link",
                "options": dt,
                "insert_after": prev_entry,
            }
        )
        prev_entry = fn

        row_fields.append(
            {
                "fieldname": fn,
                "label": lbl,
                "fieldtype": "Link",
                "options": dt,
                "insert_after": prev_row,
                "in_list_view": 1 if idx < 2 else 0,
            }
        )
        prev_row = fn

    if len(entry_fields) > 1:
        create_custom_fields(
            {
                "Cash Book Entry": entry_fields,
                "Cash Book Account": row_fields,
            },
            update=True,
        )
        frappe.clear_cache(doctype="Cash Book Entry")
        frappe.clear_cache(doctype="Cash Book Account")
