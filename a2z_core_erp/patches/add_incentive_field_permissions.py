"""Only the incentive roles (and Accounts Manager) may see the Sales Incentive tab of a Sales Invoice.

The tab's fields sit on permission level 2. This adds a read permission at that level for each role,
next to the Sales Invoice permissions already on the site. Safe to run again.
"""

import frappe
from frappe.permissions import add_permission, update_permission_property

ROLES = ("Accounts Manager", "Incentive Admin", "Incentive Senior Management", "Incentive Finance", "Incentive Approver", "System Manager")


def execute():
	try:
		for role in ROLES:
			_grant(role)
	except Exception:
		_log_error()


def _grant(role):
	try:
		if not frappe.db.exists("Role", role):
			return
		add_permission("Sales Invoice", role, 2)
		update_permission_property("Sales Invoice", role, 2, "read", 1)
		frappe.db.commit()
	except Exception:
		frappe.db.rollback()
		_log_error()


def _log_error():
	try:
		frappe.log_error("Sales Incentive: field permission patch", frappe.get_traceback())
	except Exception:
		pass
