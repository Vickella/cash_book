import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt, nowdate

test_ignore = ["Employee", "Customer", "Supplier", "Shareholder", "Company", "Account", "Cost Center", "Project"]


class TestCashBookEntry(FrappeTestCase):
    def test_multi_row_dimensions_gl_reconciliation_and_cancel(self):
        from cash_book.cah_book.report.cash_book_report.cash_book_report import execute as run_cb_report
        from cash_book.cah_book.report.expense_analysis.expense_analysis import execute as run_exp_report

        company = frappe.db.get_value("Company", {"is_group": 0}, "name")
        cash_acc = frappe.db.get_value(
            "Account", {"company": company, "account_type": ["in", ["Cash", "Bank"]], "is_group": 0, "disabled": 0}, "name"
        )
        exp_acc = frappe.db.get_value(
            "Account", {"company": company, "root_type": "Expense", "is_group": 0, "disabled": 0}, "name"
        )
        cc = frappe.db.get_value("Cost Center", {"company": company, "is_group": 0}, "name")
        if not (company and cash_acc and exp_acc and cc):
            self.skipTest("Missing base company/account/cost center fixtures")

        today = nowdate()
        cb = frappe.get_doc({
            "doctype": "Cash Book Entry",
            "account_type": "Cash Entry",
            "company": company,
            "account": cash_acc,
            "cost_center": cc,
            "reference_date": today,
            "reference": "TEST-CB-DIM-001",
            "accounting_entries": [
                {"post_date": today, "account": exp_acc, "debit": 120.0, "credit": 0.0, "cost_center": cc, "remarks": "Split 1"},
                {"post_date": today, "account": exp_acc, "debit": 80.0, "credit": 0.0, "cost_center": cc, "remarks": "Split 2"},
            ],
        }).insert(ignore_permissions=True)
        cb.submit()

        je_name = frappe.db.get_value("Journal Entry", {"custom_cashbook_entry_ref": cb.name, "docstatus": 1}, "name")
        self.assertTrue(je_name)

        # Verify Cash Book Report reconciles Opening + Receipts - Payments = Closing
        cols, rows, _, _, summary = run_cb_report({
            "company": company,
            "account": cash_acc,
            "from_date": today,
            "to_date": today,
            "view_mode": "Detailed Cash Book",
        })
        self.assertTrue(any(r.get("voucher_no") == je_name for r in rows))
        opening = summary[0]["value"]
        receipts = summary[1]["value"]
        payments = summary[2]["value"]
        closing = summary[3]["value"]
        self.assertAlmostEqual(closing, flt(opening + receipts - payments, 2), places=2)

        # Verify Expense Analysis captures the 200.00 split without double counting
        _, exp_rows = run_exp_report({
            "company": company,
            "from_date": today,
            "to_date": today,
            "view_mode": "Detailed Expenses",
        })
        je_exp = sum(flt(r.get("net_expense")) for r in exp_rows if r.get("voucher_no") == je_name)
        self.assertAlmostEqual(je_exp, 200.0, places=2)

        # Cancel Cash Book Entry -> linked Journal Entry must cancel cleanly
        cb.cancel()
        self.assertEqual(frappe.db.get_value("Journal Entry", je_name, "docstatus"), 2)

    def test_workspace_positioning_and_split_dimensional_attribution(self):
        from cash_book.setup.workspace import ensure_cash_book_workspace
        from cash_book.cah_book.report.cash_book_report.cash_book_report import execute as run_cb_report

        ensure_cash_book_workspace()
        ws = frappe.get_doc("Workspace", "Cash Book")
        self.assertEqual(ws.parent_page, "Accounting")
        self.assertEqual(ws.icon, "money-coins-1")
        self.assertEqual(int(ws.is_hidden or 0), 0)
        if frappe.db.exists("Workspace", "Receivables"):
            self.assertGreater(ws.sequence_id, frappe.db.get_value("Workspace", "Receivables", "sequence_id"))
        if frappe.db.exists("Workspace", "Financial Reports"):
            self.assertLess(ws.sequence_id, frappe.db.get_value("Workspace", "Financial Reports", "sequence_id"))

        # Split payment attribution across 2 cost centers
        company = frappe.db.get_value("Company", {"is_group": 0}, "name")
        cash_acc = frappe.db.get_value(
            "Account", {"company": company, "account_type": ["in", ["Cash", "Bank"]], "is_group": 0, "disabled": 0}, "name"
        )
        exp_acc = frappe.db.get_value(
            "Account", {"company": company, "root_type": "Expense", "is_group": 0, "disabled": 0}, "name"
        )
        ccs = frappe.get_all("Cost Center", filters={"company": company, "is_group": 0}, pluck="name", limit=2)
        if len(ccs) < 2:
            # Create second cost center if only 1 exists
            parent_cc = frappe.db.get_value("Cost Center", {"company": company, "is_group": 1}, "name")
            if parent_cc and not frappe.db.exists("Cost Center", f"Test Split CC - {frappe.get_cached_value('Company', company, 'abbr')}"):
                cc2 = frappe.get_doc({
                    "doctype": "Cost Center",
                    "cost_center_name": "Test Split CC",
                    "parent_cost_center": parent_cc,
                    "company": company,
                }).insert(ignore_permissions=True).name
                ccs.append(cc2)
        if len(ccs) >= 2 and cash_acc and exp_acc:
            today = nowdate()
            cb = frappe.get_doc({
                "doctype": "Cash Book Entry",
                "account_type": "Cash Entry",
                "company": company,
                "account": cash_acc,
                "cost_center": ccs[0],
                "reference_date": today,
                "reference": "TEST-SPLIT-500",
                "accounting_entries": [
                    {"post_date": today, "account": exp_acc, "debit": 300.0, "credit": 0.0, "cost_center": ccs[0], "remarks": "Part A"},
                    {"post_date": today, "account": exp_acc, "debit": 200.0, "credit": 0.0, "cost_center": ccs[1], "remarks": "Part B"},
                ],
            }).insert(ignore_permissions=True)
            cb.submit()
            je_name = frappe.db.get_value("Journal Entry", {"custom_cashbook_entry_ref": cb.name, "docstatus": 1}, "name")
            _, rows_b, _, _, _ = run_cb_report({
                "company": company, "account": cash_acc, "cost_center": ccs[1],
                "from_date": today, "to_date": today, "view_mode": "Detailed Cash Book",
            })
            matched = [r for r in rows_b if r.get("voucher_no") == je_name]
            self.assertTrue(matched)
            self.assertAlmostEqual(sum(flt(r.get("payments")) for r in matched), 200.0, places=2)
            cb.cancel()
