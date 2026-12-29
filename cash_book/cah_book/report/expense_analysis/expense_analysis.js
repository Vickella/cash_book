frappe.query_reports["Expense Analysis"] = {
    filters: [
        {
            fieldname: "company",
            label: __("Company"),
            fieldtype: "Link",
            options: "Company",
            default: frappe.defaults.get_user_default("Company"),
            reqd: 1,
        },
        {
            fieldname: "view_mode",
            label: __("View Mode"),
            fieldtype: "Select",
            options: "Detailed Expenses\nSummary by Resource\nSummary by Branch\nSummary by Business Unit\nSummary by Account\nUnallocated Expenses",
            default: "Detailed Expenses",
        },
        { fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.month_start(), reqd: 1 },
        { fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.month_end(), reqd: 1 },
        { fieldname: "account", label: __("Expense Account"), fieldtype: "Link", options: "Account" },
        { fieldname: "cost_center", label: __("Cost Center"), fieldtype: "Link", options: "Cost Center" },
        { fieldname: "project", label: __("Project"), fieldtype: "Link", options: "Project" },
    ],
    onload(report) {
        frappe.db.get_list("Accounting Dimension", { filters: { disabled: 0 }, fields: ["fieldname", "label", "document_type"] }).then((dims) => {
            (dims || []).forEach((d) => {
                if (!report.get_filter(d.fieldname)) {
                    report.page.add_field({
                        fieldname: d.fieldname,
                        label: __(d.label || d.document_type),
                        fieldtype: "Link",
                        options: d.document_type,
                        change() { report.refresh(); },
                    });
                }
            });
        });
    },
};
