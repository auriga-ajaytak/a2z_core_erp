frappe.ui.form.on("Sales Incentive Policy", {
	setup(frm) {
		frm.set_query("client_site", () => ({
			filters: frm.doc.entity ? { custom_entity: frm.doc.entity } : {},
		}));
		frm.set_query("employee", "commission_team", () => ({
			filters: { company: frm.doc.entity, status: "Active" },
		}));
		frm.set_query("supplier", "commission_team", () => ({
			filters: { supplier_group: ["in", frm.referral_groups || []] },
		}));
	},
	refresh(frm) {
		frappe.db.get_single_value("General Settings", "si_enabled").then((enabled) => {
			if (enabled === 0 || enabled === "0") {
				frm.dashboard.set_headline(__("Sales Incentive is switched off in General Settings. This policy will not be picked on new Sales Invoices."), "orange");
			}
		});
		set_exception_flag(frm);
		show_stale_invoices(frm);
		frappe.db
			.get_list("Supplier Group", {
				filters: { is_external_referral_group: 1 },
				pluck: "name",
				limit: 100,
			})
			.then((groups) => (frm.referral_groups = groups));
	},
	before_workflow_action(frm) {
		// Approving an exception policy asks for the approval note first.
		// Approve already asks for the approval note, so it needs no extra confirmation.
		if (frm.selected_workflow_action !== "Approve") return confirm_workflow_action(frm);
		if (!frm.doc.is_exception) return;
		// The workflow button froze the screen; release it so the dialog can be used.
		frappe.dom.unfreeze();
		return new Promise((resolve, reject) => {
			let confirmed = false;
			const dialog = new frappe.ui.Dialog({
				title: __("Approve Exception Policy"),
				fields: [
					{
						fieldname: "note",
						fieldtype: "Small Text",
						label: __("Approval Note"),
						reqd: 1,
						default: frm.doc.exception_approval_note,
						description: __("Why is this exception policy approved?"),
					},
				],
				primary_action_label: __("Approve"),
				primary_action(values) {
					confirmed = true;
					// apply_workflow reloads the doc from the database, so save the note first
					frappe
						.xcall("a2z_core_erp.a2z_core_erp.sales_incentive.policy.save_approval_note", {
							name: frm.doc.name,
							note: values.note,
						})
						.then(() => {
							frm.doc.exception_approval_note = values.note;
							dialog.hide();
							frappe.dom.freeze();
							resolve();
						})
						.catch(() => {
							confirmed = false;
						});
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
	},
	applied_management_fee(frm) {
		set_exception_flag(frm);
	},
	entity(frm) {
		frm.set_value("client_site", null);
	},
});

// A fee below the limit makes the policy an exception, so the admin can enter the rate by hand.
// The server sets the same flag on save; this only unlocks the Net Commission Rate field earlier.
function set_exception_flag(frm) {
	if (frm.doc.docstatus !== 0 || frm.doc.status === "Active") return;
	const apply = (limit) => {
		const is_exception = frm.doc.applied_management_fee > 0 && frm.doc.applied_management_fee < limit ? 1 : 0;
		if (frm.doc.is_exception !== is_exception) {
			frm.doc.is_exception = is_exception;
			frm.refresh_fields(["is_exception", "net_commission_rate", "exception_section"]);
			if (!is_exception && frm.is_new()) frm.set_value("net_commission_rate", null);
		}
	};
	if (frm.exception_fee_limit !== undefined) return apply(frm.exception_fee_limit);
	frappe
		.xcall("a2z_core_erp.a2z_core_erp.sales_incentive.slab.get_exception_fee")
		.then((limit) => {
			frm.exception_fee_limit = limit;
			apply(limit);
		});
}

// Tell the admin how many invoices still use an older rate, since invoices keep their frozen copy.
function show_stale_invoices(frm) {
	if (frm.is_new()) return;
	frappe
		.xcall("a2z_core_erp.a2z_core_erp.sales_incentive.policy.get_stale_invoice_count", { name: frm.doc.name })
		.then((r) => {
			if (r.total) {
				frm.dashboard.add_comment(
					__("{0} submitted invoice(s) use this policy; {1} still use an older rate.", [r.total, r.older]),
					r.older ? "yellow" : "blue",
					true
				);
			}
		});
}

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
