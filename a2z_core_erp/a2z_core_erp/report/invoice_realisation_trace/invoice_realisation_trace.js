frappe.query_reports["Invoice Realisation Trace"] = {
	filters: [
		{
			fieldname: "company",
			label: __("Company"),
			fieldtype: "Link",
			options: "Company",
			default: frappe.defaults.get_user_default("Company"),
			on_change: () => frappe.query_report.set_filter_value("client_site", ""),
		},
		{
			fieldname: "client_site",
			label: __("Client Site"),
			fieldtype: "Link",
			options: "Customer",
			get_query: () => {
				const company = frappe.query_report.get_filter_value("company");
				return { filters: company ? { custom_entity: company } : {} };
			},
		},
		{ fieldname: "sales_invoice", label: __("Sales Invoice"), fieldtype: "Link", options: "Sales Invoice" },
		{ fieldname: "from_date", label: __("Invoice From"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("Invoice To"), fieldtype: "Date" },
		{ fieldname: "status", label: __("Entry Status"), fieldtype: "Select", options: "\nAwaiting Clearance\nRealised\nException\nReversed" },
	],
};
