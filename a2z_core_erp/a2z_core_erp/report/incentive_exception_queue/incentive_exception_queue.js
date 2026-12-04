frappe.query_reports["Incentive Exception Queue"] = {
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
		{ fieldname: "from_date", label: __("Opened From"), fieldtype: "Date" },
		{ fieldname: "to_date", label: __("Opened To"), fieldtype: "Date" },
		{ fieldname: "as_on_date", label: __("As On Date"), fieldtype: "Date", default: frappe.datetime.get_today() },
	],
};
