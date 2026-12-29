import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt, getdate


def _get_site_dimension_fields():
    """Return list of configured Accounting Dimension fieldnames on this site + cost_center/project."""
    dims = ["cost_center", "project"]
    if frappe.db.exists("DocType", "Accounting Dimension"):
        for d in frappe.get_all("Accounting Dimension", filters={"disabled": 0}, pluck="fieldname"):
            if d and d not in dims:
                dims.append(d)
    return dims


def _inherit_row_or_doc_dimensions(obj, company=None):
    """Safely inherit branch/mine/business_unit from linked masters when present on this site."""
    res_name = obj.get("resource") if hasattr(obj, "get") else getattr(obj, "resource", None)
    if res_name and frappe.db.exists("DocType", "Mining Resource") and frappe.db.exists("Mining Resource", res_name):
        rvals = frappe.db.get_value(
            "Mining Resource", res_name, ["company", "mine", "owning_branch", "business_unit"], as_dict=True
        )
        if rvals:
            if company and rvals.company and rvals.company != company:
                frappe.throw(_("Resource {0} belongs to company {1}, not {2}.").format(res_name, rvals.company, company))
            if hasattr(obj, "mine") and not obj.get("mine") and rvals.mine:
                obj.mine = rvals.mine
            if hasattr(obj, "branch") and not obj.get("branch") and rvals.owning_branch:
                obj.branch = rvals.owning_branch
            if hasattr(obj, "business_unit") and not obj.get("business_unit") and rvals.business_unit:
                obj.business_unit = rvals.business_unit

    mine_name = obj.get("mine") if hasattr(obj, "get") else getattr(obj, "mine", None)
    if mine_name and frappe.db.exists("DocType", "Mine") and frappe.db.exists("Mine", mine_name):
        mvals = frappe.db.get_value("Mine", mine_name, ["company", "branch", "business_unit"], as_dict=True)
        if mvals:
            if company and mvals.company and mvals.company != company:
                frappe.throw(_("Mine {0} belongs to company {1}, not {2}.").format(mine_name, mvals.company, company))
            if hasattr(obj, "branch") and not obj.get("branch") and mvals.branch:
                obj.branch = mvals.branch
            if hasattr(obj, "business_unit") and not obj.get("business_unit") and mvals.business_unit:
                obj.business_unit = mvals.business_unit


class CashBookEntry(Document):
    def validate(self):
        dim_fields = _get_site_dimension_fields()
        _inherit_row_or_doc_dimensions(self, company=self.company)

        for row in self.get("accounting_entries") or []:
            _inherit_row_or_doc_dimensions(row, company=self.company)
            # Fill missing row-level dimensions from document-level defaults without overwriting explicit row allocations
            for dim in dim_fields:
                if hasattr(row, dim) and not row.get(dim) and hasattr(self, dim) and self.get(dim):
                    row.set(dim, self.get(dim))

    def before_save(self):
        required_fields = [
            "company",
            "account",
            "account_type",
            "reference_date",
            "reference",
        ]
        missing_main = [field for field in required_fields if not self.get(field)]
        child_table_name = "accounting_entries"
        if not self.get(child_table_name):
            frappe.throw("Please add at least one row in 'Cash Book Account' before saving.")

        missing_child_rows = []
        for idx, row in enumerate(self.get(child_table_name), start=1):
            missing_child_fields = []
            debit = row.get("debit")
            credit = row.get("credit")
            if not debit and not credit:
                missing_child_fields.append("Missing Debit or Credit")
            if debit and credit:
                missing_child_fields.append("only one of Debit or Credit (not both)")
            if row.get("account") == self.account:
                missing_child_fields.append(f"Child account cannot be same as parent account ({self.account})")
            if missing_child_fields:
                missing_child_rows.append(f"Row {idx}: {', '.join(missing_child_fields)}")

        if missing_main or missing_child_rows:
            msg = ""
            if missing_main:
                msg += f"<b>Missing in main form:</b> {', '.join(missing_main)}<br>"
            if missing_child_rows:
                msg += "<b>Issues in child table:</b><br>" + "<br>".join(missing_child_rows)
            frappe.throw(msg)

    def on_submit(self):
        name = self.name
        dim_fields = _get_site_dimension_fields()
        parent_dims = {d: self.get(d) for d in dim_fields if hasattr(self, d) and self.get(d)}

        frappe.db.savepoint("before_cashbook_submit")
        try:
            grouped_entries = {}
            for row in self.accounting_entries:
                grouped_entries.setdefault(row.post_date or self.reference_date, []).append(row)

            for date, rows in grouped_entries.items():
                accounts = []
                for row in rows:
                    row_dims = {
                        d: row.get(d) or parent_dims.get(d)
                        for d in dim_fields
                        if (hasattr(row, d) and row.get(d)) or parent_dims.get(d)
                    }
                    accounts.append({
                        "account": row.account,
                        "debit": row.debit or 0,
                        "credit": row.credit or 0,
                        "party_type": row.party_type,
                        "party": row.party,
                        "reference": row.get("reference"),
                        "user_remark": row.get("remarks"),
                        "dimensions": row_dims,
                    })
                create_custom_journal_entry(
                    company=self.company,
                    account_type=self.account_type,
                    main_account=self.account,
                    posting_date=date,
                    accounts=accounts,
                    reference=self.reference,
                    reference_date=self.reference_date,
                    remarks=f"Generated from Cash Book Entry {self.name}",
                    custom_cashbook_entry_ref=name,
                    cost_center=self.get("cost_center"),
                    project=self.get("project"),
                    parent_dimensions=parent_dims,
                )

            frappe.msgprint(_("All journals created successfully!"))

        except Exception as e:
            frappe.db.rollback(save_point="before_cashbook_submit")
            frappe.throw(_("Journal creation failed: {0}. Cash Book not submitted.").format(str(e)))

    def on_cancel(self):
        """Cancel linked Journal Entries cleanly when Cash Book Entry is cancelled."""
        linked_jes = frappe.get_all(
            "Journal Entry",
            filters={"custom_cashbook_entry_ref": self.name, "docstatus": 1},
            pluck="name",
        )
        for je_name in linked_jes:
            je = frappe.get_doc("Journal Entry", je_name)
            je.flags.ignore_permissions = True
            je.cancel()


@frappe.whitelist()
def create_custom_journal_entry(
    company,
    account_type,
    main_account,
    posting_date,
    accounts,
    custom_cashbook_entry_ref,
    reference=None,
    reference_date=None,
    remarks=None,
    cost_center=None,
    project=None,
    parent_dimensions=None,
):
    from erpnext.setup.utils import get_exchange_rate

    company_currency = frappe.get_cached_value("Company", company, "default_currency")
    main_acc_currency = frappe.get_cached_value("Account", main_account, "account_currency") or company_currency

    involved_currencies = {company_currency, main_acc_currency}
    for acc in accounts:
        acc_currency = frappe.get_cached_value("Account", acc.get("account"), "account_currency") or company_currency
        involved_currencies.add(acc_currency)

    je = frappe.new_doc("Journal Entry")
    je.voucher_type = account_type
    je.company = company
    je.posting_date = getdate(posting_date)
    je.cheque_no = reference
    je.cheque_date = getdate(reference_date) if reference_date else getdate(posting_date)
    je.remarks = remarks
    je.custom_cashbook_entry_ref = custom_cashbook_entry_ref

    parent_dimensions = parent_dimensions or {}
    for dim, val in parent_dimensions.items():
        if val and frappe.db.has_column("Journal Entry", dim):
            je.set(dim, val)

    if len(involved_currencies) > 1:
        je.multi_currency = 1

    main_exchange_rate = 1.0
    if main_acc_currency != company_currency:
        main_exchange_rate = get_exchange_rate(main_acc_currency, company_currency, posting_date) or 1.0

    for acc in accounts:
        acc_name = acc.get("account")
        acc_currency = frappe.get_cached_value("Account", acc_name, "account_currency") or company_currency

        input_debit = flt(acc.get("debit"))
        input_credit = flt(acc.get("credit"))
        base_debit = flt(input_debit * main_exchange_rate)
        base_credit = flt(input_credit * main_exchange_rate)

        child_exchange_rate = 1.0
        if acc_currency != company_currency:
            child_exchange_rate = get_exchange_rate(acc_currency, company_currency, posting_date) or 1.0

        debit_in_account_currency = flt(base_debit / child_exchange_rate) if child_exchange_rate else base_debit
        credit_in_account_currency = flt(base_credit / child_exchange_rate) if child_exchange_rate else base_credit

        row_dims = acc.get("dimensions") or {}
        row_dict = {
            "account": acc_name,
            "debit_in_account_currency": debit_in_account_currency,
            "credit_in_account_currency": credit_in_account_currency,
            "debit": base_debit,
            "credit": base_credit,
            "exchange_rate": child_exchange_rate,
            "party_type": acc.get("party_type"),
            "party": acc.get("party"),
            "reference_": acc.get("reference"),
            "user_remark": acc.get("user_remark"),
            "account_currency": acc_currency,
            "cost_center": row_dims.get("cost_center") or cost_center,
            "project": row_dims.get("project") or project,
        }
        for dim, val in row_dims.items():
            if dim not in ("cost_center", "project") and val and frappe.db.has_column("Journal Entry Account", dim):
                row_dict[dim] = val
        je.append("accounts", row_dict)

        # Offsetting row (Main account) carries document-level dimensions for clean bank/cash attribution
        offset_base = {
            "account": main_account,
            "exchange_rate": main_exchange_rate,
            "account_currency": main_acc_currency,
            "cost_center": cost_center,
            "project": project,
        }
        for dim, val in parent_dimensions.items():
            if dim not in ("cost_center", "project") and val and frappe.db.has_column("Journal Entry Account", dim):
                offset_base[dim] = val

        if input_debit > 0:
            offset_base["credit_in_account_currency"] = input_debit
            offset_base["credit"] = base_debit
            je.append("accounts", offset_base)
        elif input_credit > 0:
            offset_base["debit_in_account_currency"] = input_credit
            offset_base["debit"] = base_credit
            je.append("accounts", offset_base)

    je.save()
    je.submit()
    return f"Journal Entry {je.name} created successfully!"


def get_account_query(doctype, txt, searchfield, start, page_len, filters):
    company = filters.get("company")
    return frappe.db.sql(
        """
        SELECT name
        FROM `tabAccount`
        WHERE account_type IN ('Bank', 'Cash')
          AND is_group = 0
          AND disabled = 0
          AND company = %s
          AND {key} LIKE %s
        ORDER BY name
        LIMIT %s OFFSET %s
        """.format(key=searchfield),
        (company, f"%{txt}%", page_len, start),
    )
