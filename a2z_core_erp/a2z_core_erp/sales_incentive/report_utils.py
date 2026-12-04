"""Shared helpers of the Sales Incentive reports (UC-G01..G07): access, filters, ageing, columns."""

import frappe
from frappe import _
from frappe.utils import date_diff, getdate, today

REPORT_ROLES = ("Accounts Manager", "Incentive Admin", "Incentive Senior Management", "Incentive Finance", "Incentive Approver", "System Manager")
DEFAULT_BRACKETS = (("0-30", 0, 30), ("31-60", 31, 60), ("61-90", 61, 90), ("90+", 91, None))


# ---- pure ----


def bracket_for(days, brackets):
	"""Label of the bracket holding `days`; None when it fits none (UC-G03)."""
	for label, low, high in brackets:
		if days >= low and (high is None or days <= high):
			return label
	return None


def days_between(start, end):
	return max(date_diff(getdate(end), getdate(start)), 0) if start else 0


def sum_by_bracket(items, brackets):
	"""items: (days, amount) pairs. Returns {label: amount}."""
	out = {label: 0.0 for label, _low, _high in brackets}
	for days, amount in items:
		label = bracket_for(days, brackets)
		if label:
			out[label] += amount
	return out


# ---- frappe wrappers ----


def check_access():
	if not set(REPORT_ROLES) & set(frappe.get_roles()):
		frappe.throw(_("You are not allowed to view the Sales Incentive reports."), frappe.PermissionError)


def get_brackets(style=None):
	"""Default brackets, or the custom set from General Settings (UC-G03)."""
	if style != "Custom":
		return list(DEFAULT_BRACKETS)
	rows = frappe.get_doc("General Settings").get("si_custom_ageing_brackets") or []
	if not rows:
		frappe.throw(_("Custom Ageing Brackets are empty in General Settings > Sales Incentive Parameters."))
	return [(r.label, int(r.from_days or 0), int(r.to_days) if r.to_days else None) for r in sorted(rows, key=lambda r: r.from_days or 0)]


def common_filters(filters, date_field, extra=()):
	"""Equality filters plus a date range, as a frappe filter dict."""
	out = {}
	for key in ("company", "client_site", *extra):
		if filters.get(key):
			out[key] = filters[key]
	if filters.get("from_date") and filters.get("to_date"):
		out[date_field] = ("between", [filters["from_date"], filters["to_date"]])
	elif filters.get("from_date"):
		out[date_field] = (">=", filters["from_date"])
	elif filters.get("to_date"):
		out[date_field] = ("<=", filters["to_date"])
	return out


def col(label, fieldname, fieldtype="Data", options=None, width=120):
	c = {"label": _(label), "fieldname": fieldname, "fieldtype": fieldtype, "width": width}
	if options:
		c["options"] = options
	return c


def bracket_columns(brackets):
	return [col(label, f"b_{i}", "Currency", width=110) for i, (label, _low, _high) in enumerate(brackets)]


def bracket_cells(amounts_by_label, brackets):
	return {f"b_{i}": amounts_by_label.get(label, 0.0) for i, (label, _low, _high) in enumerate(brackets)}


def as_of(filters):
	return filters.get("as_on_date") or today()
