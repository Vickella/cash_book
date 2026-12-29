frappe.ui.form.on("Cash Book Entry", {
    setup(frm) {
        frm.set_query("account", () => ({
            filters: {
                company: frm.doc.company || undefined,
                account_type: ["in", ["Bank", "Cash"]],
                is_group: 0,
                disabled: 0,
            },
        }));
        frm.set_query("cost_center", () => ({
            filters: { company: frm.doc.company || undefined, is_group: 0 },
        }));
        frm.set_query("project", () => ({
            filters: frm.doc.company ? { company: frm.doc.company } : {},
        }));
        frm.set_query("account", "accounting_entries", () => ({
            filters: {
                company: frm.doc.company || undefined,
                is_group: 0,
                disabled: 0,
            },
        }));
        if (frm.fields_dict.mine) {
            frm.set_query("mine", () => ({
                filters: {
                    company: frm.doc.company || undefined,
                    branch: frm.doc.branch || undefined,
                },
            }));
        }
        if (frm.fields_dict.resource) {
            frm.set_query("resource", () => ({
                filters: {
                    company: frm.doc.company || undefined,
                    owning_branch: frm.doc.branch || undefined,
                    mine: frm.doc.mine || undefined,
                },
            }));
        }
    },

    resource(frm) {
        if (!frm.doc.resource) return;
        frappe.db.get_value(
            "Mining Resource",
            frm.doc.resource,
            ["mine", "owning_branch", "business_unit"],
            (r) => {
                if (!r) return;
                if (r.owning_branch && frm.fields_dict.branch && !frm.doc.branch) frm.set_value("branch", r.owning_branch);
                if (r.business_unit && frm.fields_dict.business_unit && !frm.doc.business_unit) frm.set_value("business_unit", r.business_unit);
                if (r.mine && frm.fields_dict.mine && !frm.doc.mine) frm.set_value("mine", r.mine);
            }
        );
    },
});

frappe.ui.form.on("Cash Book Account", {
    resource(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (!row.resource) return;
        frappe.db.get_value(
            "Mining Resource",
            row.resource,
            ["mine", "owning_branch", "business_unit"],
            (r) => {
                if (!r) return;
                if (r.owning_branch && !row.branch) frappe.model.set_value(cdt, cdn, "branch", r.owning_branch);
                if (r.business_unit && !row.business_unit) frappe.model.set_value(cdt, cdn, "business_unit", r.business_unit);
                if (r.mine && !row.mine) frappe.model.set_value(cdt, cdn, "mine", r.mine);
            }
        );
    },
});
