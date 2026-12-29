frappe.query_reports["Cash Book Report"] = {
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
            label: __("Reporting View"),
            fieldtype: "Select",
            options: "Detailed Cash Book\nDaily Summary\nWeekly Summary\nMonthly Summary\nSummary by Account\nSummary by Branch\nSummary by Business Unit\nSummary by Mine\nSummary by Resource\nSummary by Cost Center\nSummary by Project",
            default: "Detailed Cash Book",
        },
        {
            fieldname: "date_period",
            label: __("Date Period"),
            fieldtype: "Select",
            options: "Custom Date Range\nToday\nYesterday\nThis Week\nLast Week\nThis Month\nLast Month\nThis Quarter\nThis Year\nLast Year",
            default: "This Month",
            on_change(report) {
                const p = report.get_filter_value("date_period");
                const today = frappe.datetime.get_today();
                if (p === "Today") {
                    report.set_filter_value({ from_date: today, to_date: today });
                } else if (p === "Yesterday") {
                    const y = frappe.datetime.add_days(today, -1);
                    report.set_filter_value({ from_date: y, to_date: y });
                } else if (p === "This Week") {
                    report.set_filter_value({ from_date: frappe.datetime.week_start(), to_date: frappe.datetime.week_end() });
                } else if (p === "Last Week") {
                    const ws = frappe.datetime.add_days(frappe.datetime.week_start(), -7);
                    report.set_filter_value({ from_date: ws, to_date: frappe.datetime.add_days(ws, 6) });
                } else if (p === "This Month") {
                    report.set_filter_value({ from_date: frappe.datetime.month_start(), to_date: frappe.datetime.month_end() });
                } else if (p === "Last Month") {
                    const lm = frappe.datetime.add_months(frappe.datetime.month_start(), -1);
                    report.set_filter_value({ from_date: lm, to_date: frappe.datetime.month_end(lm) });
                } else if (p === "This Quarter") {
                    report.set_filter_value({ from_date: frappe.datetime.quarter_start(), to_date: frappe.datetime.quarter_end() });
                } else if (p === "This Year") {
                    report.set_filter_value({ from_date: frappe.datetime.year_start(), to_date: frappe.datetime.year_end() });
                } else if (p === "Last Year") {
                    const ly = frappe.datetime.add_months(frappe.datetime.year_start(), -12);
                    report.set_filter_value({ from_date: ly, to_date: frappe.datetime.add_days(frappe.datetime.year_start(), -1) });
                }
            },
        },
        { fieldname: "from_date", label: __("From Date"), fieldtype: "Date", default: frappe.datetime.month_start(), reqd: 1 },
        { fieldname: "to_date", label: __("To Date"), fieldtype: "Date", default: frappe.datetime.month_end(), reqd: 1 },
        {
            fieldname: "account",
            label: __("Cash / Bank Account"),
            fieldtype: "Link",
            options: "Account",
            get_query() {
                return { filters: { company: frappe.query_report.get_filter_value("company"), account_type: ["in", ["Bank", "Cash"]], is_group: 0 } };
            },
        },
        { fieldname: "currency", label: __("Currency"), fieldtype: "Link", options: "Currency" },
        { fieldname: "cost_center", label: __("Cost Center"), fieldtype: "Link", options: "Cost Center" },
        { fieldname: "project", label: __("Project"), fieldtype: "Link", options: "Project" },
        { fieldname: "voucher_type", label: __("Voucher Type"), fieldtype: "Select", options: "\nJournal Entry\nPayment Entry\nSales Invoice\nPurchase Invoice" },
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
