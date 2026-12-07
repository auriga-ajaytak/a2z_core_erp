"""Incentive Exception Queue (UC-G06): realisation entries that need a person to look at them."""

import frappe

from a2z_core_erp.a2z_core_erp.sales_incentive.report_utils import as_of, check_access, col, common_filters, days_between

ENTRY = "Incentive Realisation Entry"


def execute(filters=None):
	check_access()
	filters = frappe._dict(filters or {})
	return get_columns(), get_data(filters)


def get_columns():
	return [
		col("Realisation Entry", "name", "Link", ENTRY, 130), col("Client Site", "client_site", "Link", "Customer", 160),
		col("Sales Invoice", "sales_invoice", "Link", "Sales Invoice", 150), col("Voucher Type", "source_voucher_type", width=110),
		col("Receipt Voucher", "source_voucher", "Dynamic Link", "source_voucher_type", 160), col("Status", "status", width=110),
		col("Settled", "amount_settled", "Currency", width=105), col("Open Since", "creation", "Date", width=95), col("Open (days)", "age", "Int", width=85),
		col("Reason", "exception_reason", width=320),
	]


def get_data(filters):
	query = common_filters(filters, "creation", extra=())
	rows = frappe.get_all(
		ENTRY, filters=query, or_filters=[["status", "=", "Exception"], ["review_needed", "=", 1]],
		fields=["name", "client_site", "sales_invoice", "source_voucher_type", "source_voucher", "status", "amount_settled", "creation", "exception_reason"], order_by="creation",
	)
	rows = [r for r in rows if r.status != "Reversed"]
	on = as_of(filters)
	for r in rows:
		r["age"] = days_between(r.creation, on)
	return rows
