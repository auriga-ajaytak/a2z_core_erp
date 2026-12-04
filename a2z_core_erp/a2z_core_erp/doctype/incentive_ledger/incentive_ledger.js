frappe.ui.form.on("Incentive Ledger", {
	refresh(frm) {
		const pending = frm.doc.status === "Clawback Pending" && frm.doc.member_type === "External" && !frm.doc.payout_batch;
		if (!pending) return;
		frm.add_custom_button(__("Raise Debit Note"), () => {
			frappe.confirm(
				__("Raise a Debit Note for all pending clawbacks of {0}? Use this only when no later payout will net them.", [frm.doc.member_name || frm.doc.supplier]),
				() => {
					frappe.call({
						method: "a2z_core_erp.a2z_core_erp.sales_incentive.reversal.raise_debit_note",
						args: { supplier: frm.doc.supplier, company: frm.doc.company },
						freeze: true,
						callback(r) {
							if (r.message) frappe.set_route("Form", "Purchase Invoice", r.message);
						},
					});
				}
			);
		});
	},
});
