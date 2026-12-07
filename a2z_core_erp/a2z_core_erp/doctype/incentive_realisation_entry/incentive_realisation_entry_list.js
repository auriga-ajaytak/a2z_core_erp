frappe.listview_settings["Incentive Realisation Entry"] = {
	onload(listview) {
		listview.page.add_inner_button(__("Run Realisation Check"), () => {
			frappe.call({
				method: "a2z_core_erp.a2z_core_erp.sales_incentive.realisation.run_realisation_check",
				freeze: true,
				freeze_message: __("Checking receipts..."),
				callback(r) {
					frappe.msgprint(__("Checked {0} Payment Entries.", [r.message]));
					listview.refresh();
				},
			});
		});
	},
	get_indicator(doc) {
		const colors = { Realised: "green", "Awaiting Clearance": "orange", Exception: "red", Reversed: "gray" };
		return [__(doc.status), colors[doc.status] || "gray", "status,=," + doc.status];
	},
};
