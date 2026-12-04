frappe.ui.form.on("Incentive Payout Batch", {
	before_workflow_action(frm) {
		return confirm_workflow_action(frm);
	},
	refresh(frm) {
		if (!frm.is_new() && frm.doc.status === "Draft") {
			frm.add_custom_button(__("Get Earnings"), () => {
				frappe.call({
					method: "a2z_core_erp.a2z_core_erp.sales_incentive.payout.get_earnings",
					args: { name: frm.doc.name },
					freeze: true,
					freeze_message: __("Checking receipts and picking earnings..."),
					callback(r) {
						frappe.show_alert({
							message: __("{0} rows picked, {1} member(s) deferred.", [r.message.rows, r.message.deferred]),
							indicator: "green",
						});
						frm.reload_doc();
					},
				});
			});
		}
		if (frm.doc.docstatus === 1 && ["Approved", "Booked"].includes(frm.doc.status)) {
			frm.add_custom_button(__("Create Vouchers"), () => {
				frappe.call({
					method: "a2z_core_erp.a2z_core_erp.sales_incentive.booking.create_vouchers",
					args: { name: frm.doc.name },
					freeze: true,
					freeze_message: __("Creating Purchase Invoices and Additional Salaries..."),
					callback(r) {
						const { created, failed, moved } = r.message;
						let msg = __("{0} voucher(s) created.", [created.length]);
						if (failed.length) msg += "<br><br>" + __("Not created:") + "<br>" + failed.join("<br>");
						if (moved && moved.length) msg += "<br><br>" + __("Date moved:") + "<br>" + moved.join("<br>");
						frappe.msgprint({ title: __("Create Vouchers"), message: msg, indicator: failed.length || (moved && moved.length) ? "orange" : "green" });
						frm.reload_doc();
					},
				});
			});
		}
		const locked = frm.doc.status && frm.doc.status !== "Draft";
		frm.set_df_property("items", "cannot_add_rows", true);
		frm.set_df_property("items", "cannot_delete_rows", locked);
		frm.fields_dict.items.grid.update_docfield_property("action", "read_only", frm.doc.status === "Approved" || frm.doc.status === "Booked" || frm.doc.status === "Closed");
	},
});

// Ask before any workflow action. The workflow button freezes the screen first, so release it while asking.
function confirm_workflow_action(frm) {
	const action = frm.selected_workflow_action;
	frappe.dom.unfreeze();
	return new Promise((resolve, reject) => {
		let confirmed = false;
		const dialog = new frappe.ui.Dialog({
			title: __("Confirm {0}", [__(action)]),
			fields: [
				{
					fieldtype: "HTML",
					options: `<p>${__("Are you sure you want to {0} {1}?", [__(action), frm.doc.name])}</p>`,
				},
			],
			primary_action_label: __(action),
			primary_action() {
				confirmed = true;
				dialog.hide();
				frappe.dom.freeze();
				resolve();
			},
			onhide() {
				if (!confirmed) {
					frm.selected_workflow_action = null;
					reject();
				}
			},
		});
		dialog.show();
	});
}
