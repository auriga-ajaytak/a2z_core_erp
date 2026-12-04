"""Daily job: expire policies after their end date (UC-A08)."""

import frappe
from frappe.utils import today


def expire_policies():
	try:
		names = frappe.get_all(
			"Sales Incentive Policy",
			filters={"status": "Active", "effective_to": ("<", today())},
			pluck="name",
		)
		if names:
			frappe.db.set_value("Sales Incentive Policy", {"name": ("in", names)}, "status", "Expired")
	except Exception:
		frappe.db.rollback()
		frappe.log_error("Sales Incentive: expire policies failed", frappe.get_traceback())
