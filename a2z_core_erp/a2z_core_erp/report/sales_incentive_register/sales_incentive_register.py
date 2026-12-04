"""Sales Incentive Register (UC-G02): every ledger row with its status and booking voucher."""

import frappe

from a2z_core_erp.a2z_core_erp.sales_incentive.report_utils import check_access, col, common_filters

LEDGER = "Incentive Ledger"


def execute(filters=None):
	check_access()
	filters = frappe._dict(filters or {})
	return get_columns(), get_data(filters)


def get_columns():
	return [
		col("Ledger Row", "name", "Link", LEDGER, 120), col("Realisation Date", "realisation_date", "Date", width=105),
		col("Client Site", "client_site", "Link", "Customer", 150), col("Sales Invoice", "sales_invoice", "Link", "Sales Invoice", 150),
		col("Realisation Entry", "realisation_entry", "Link", "Incentive Realisation Entry", 130), col("Type", "member_type", width=75),
		col("Employee", "employee", "Link", "Employee", 100), col("Referrer", "supplier", "Link", "Supplier", 110), col("Member", "member_name", width=150),
		col("Role", "assigned_as", width=100), col("Share %", "allocation_percent", "Percent", width=70), col("Amount", "amount", "Currency", width=110),
		col("Status", "status", width=110), col("Full and Final", "for_full_and_final", "Check", width=75),
		col("Payout Batch", "payout_batch", "Link", "Incentive Payout Batch", 120), col("Voucher Type", "booking_voucher_type", width=110),
		col("Voucher", "booking_voucher", "Dynamic Link", "booking_voucher_type", 150), col("Reason", "reason", width=220),
	]


def get_data(filters):
	query = common_filters(filters, "realisation_date", extra=("member_type", "employee", "supplier", "status", "payout_batch", "sales_invoice"))
	rows = frappe.get_all(LEDGER, filters=query, fields=[c["fieldname"] for c in get_columns()], order_by="realisation_date, creation")
	if rows:
		rows.append({"member_name": frappe._("Total"), "amount": sum(r.amount for r in rows)})
	return rows
