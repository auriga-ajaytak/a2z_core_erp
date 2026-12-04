"""Invoice Realisation Trace (UC-G01): invoice -> receipt -> realisation -> incentive earned."""

import frappe

from a2z_core_erp.a2z_core_erp.sales_incentive.report_utils import check_access, col, common_filters

SI, ENTRY, LEDGER = "Sales Invoice", "Incentive Realisation Entry", "Incentive Ledger"


def execute(filters=None):
	check_access()
	filters = frappe._dict(filters or {})
	return get_columns(), get_data(filters)


def get_columns():
	return [
		col("Sales Invoice", "sales_invoice", "Link", SI, 150), col("Client Site", "client_site", "Link", "Customer", 160),
		col("Invoice Date", "posting_date", "Date", width=95), col("Grand Total", "grand_total", "Currency", width=110),
		col("Realisation Entry", "entry", "Link", ENTRY, 130), col("Voucher Type", "source_voucher_type", "Data", width=110),
		col("Receipt Voucher", "source_voucher", "Dynamic Link", "source_voucher_type", 160), col("Entry Status", "status", width=120),
		col("Settled", "amount_settled", "Currency", width=105), col("Received (eligible)", "amount_received", "Currency", width=115),
		col("Realisation Date", "realisation_date", "Date", width=105), col("Incentive Earned", "earned", "Currency", width=110),
		col("Incentive Paid", "paid", "Currency", width=110),
	]


def get_data(filters):
	invoice_filters = {"docstatus": 1, "is_return": 0, "incentive_policy": ("is", "set"), **_invoice_filters(filters)}
	invoices = frappe.get_all(SI, filters=invoice_filters, fields=["name", "customer", "posting_date", "grand_total"], order_by="posting_date, name")
	if not invoices:
		return []
	names = [i.name for i in invoices]
	entry_filters = {"sales_invoice": ("in", names)}
	if filters.get("status"):
		entry_filters["status"] = filters.status
	by_invoice = {}
	for e in frappe.get_all(ENTRY, filters=entry_filters, fields=["name", "sales_invoice", "source_voucher_type", "source_voucher", "status", "amount_settled", "amount_received", "realisation_date"], order_by="realisation_date, creation"):
		by_invoice.setdefault(e.sales_invoice, []).append(e)
	earned, paid = {}, {}
	for r in frappe.get_all(LEDGER, filters={"sales_invoice": ("in", names)}, fields=["realisation_entry", "amount", "status"]):
		earned[r.realisation_entry] = earned.get(r.realisation_entry, 0) + r.amount
		if r.status == "Paid":
			paid[r.realisation_entry] = paid.get(r.realisation_entry, 0) + r.amount
	rows = []
	for inv in invoices:
		entries = by_invoice.get(inv.name, [])
		if filters.get("status") and not entries:
			continue
		head = {"sales_invoice": inv.name, "client_site": inv.customer, "posting_date": inv.posting_date, "grand_total": inv.grand_total}
		if not entries:
			rows.append({**head, "status": "No receipt yet"})
		for e in entries:
			rows.append({**head, "entry": e.name, "source_voucher_type": e.source_voucher_type, "source_voucher": e.source_voucher, "status": e.status,
				"amount_settled": e.amount_settled, "amount_received": e.amount_received, "realisation_date": e.realisation_date,
				"earned": earned.get(e.name, 0), "paid": paid.get(e.name, 0)})
			head = {"sales_invoice": inv.name}  # invoice columns shown once per invoice
	return rows


def _invoice_filters(filters):
	out = common_filters({"company": filters.get("company"), "from_date": filters.get("from_date"), "to_date": filters.get("to_date")}, "posting_date")
	if filters.get("client_site"):
		out["customer"] = filters.client_site
	if filters.get("sales_invoice"):
		out["name"] = filters.sales_invoice
	return out
