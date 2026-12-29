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
