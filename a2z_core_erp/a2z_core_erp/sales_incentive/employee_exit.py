"""Switch off an exited employee's team rows (UC-A10)."""

import frappe
from frappe.query_builder import DocType


def on_employee_update(doc, method=None):
	if doc.status != "Left":
		return
	before = doc.get_doc_before_save()
	if before and before.status == "Left" and before.relieving_date == doc.relieving_date:
		return
	deactivate_rows(doc.name, doc.relieving_date)
	flag_full_and_final(doc.name)


def deactivate_rows(employee, relieving_date):
	"""Mark the employee's active rows in open policies inactive, ending at the relieving date."""
	member, policy = DocType("Commission Team Member"), DocType("Sales Incentive Policy")
	rows = (
		frappe.qb.from_(member)
		.join(policy)
		.on(member.parent == policy.name)
		.select(member.name)
		.where(
			(member.employee == employee)
			& (member.active == 1)
			& (member.parenttype == "Sales Incentive Policy")
			& policy.status.isin(("Draft", "Pending Approval", "Active"))
		)
		.run(pluck=True)
	)
	if rows:
		frappe.qb.update(member).set(member.active, 0).set(member.effective_to, relieving_date).where(
			member.name.isin(rows)
		).run()


def flag_full_and_final(employee):
	"""Pending clawbacks of an exited employee wait for the Full and Final settlement (UC-F07)."""
	frappe.db.set_value(
		"Incentive Ledger",
		{"employee": employee, "status": "Clawback Pending", "payout_batch": ("is", "not set"), "for_full_and_final": 0},
		"for_full_and_final",
		1,
	)
