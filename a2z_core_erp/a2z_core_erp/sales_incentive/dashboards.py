"""Connections panel of the Sales Incentive records (UC-G07)."""

from frappe import _


def sales_invoice_dashboard(data):
	"""Show the realisation entries and incentive rows on the Sales Invoice."""
	data.setdefault("non_standard_fieldnames", {}).update({"Incentive Realisation Entry": "sales_invoice", "Incentive Ledger": "sales_invoice"})
	data.setdefault("transactions", []).append({"label": _("Sales Incentive"), "items": ["Incentive Realisation Entry", "Incentive Ledger"]})
	return data
