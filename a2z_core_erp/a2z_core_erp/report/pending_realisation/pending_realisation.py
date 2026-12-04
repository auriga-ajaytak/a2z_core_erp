"""Pending Realisation (UC-G03): incentive still waiting for money, aged by invoice date."""

import frappe
from frappe.utils import flt

from a2z_core_erp.a2z_core_erp.sales_incentive.calculator import receipt_earning
from a2z_core_erp.a2z_core_erp.sales_incentive.report_utils import (
	as_of, bracket_cells, bracket_columns, check_access, col, common_filters, days_between, get_brackets, sum_by_bracket,
)

SI, ENTRY = "Sales Invoice", "Incentive Realisation Entry"


def execute(filters=None):
	check_access()
	filters = frappe._dict(filters or {})
	brackets = get_brackets(filters.get("ageing_style"))
	return get_columns(brackets), get_data(filters, brackets)


def get_columns(brackets):
	return [
		col("Sales Invoice", "sales_invoice", "Link", SI, 150), col("Client Site", "client_site", "Link", "Customer", 160),
		col("Invoice Date", "posting_date", "Date", width=95), col("Age (days)", "age", "Int", width=80),
		col("Grand Total", "grand_total", "Currency", width=110), col("Outstanding", "outstanding", "Currency", width=110),
		col("Awaiting Clearance", "awaiting", "Currency", width=115), col("Incentive Pending", "pending", "Currency", width=115),
		*bracket_columns(brackets),
	]


def pending_incentive(net_total, denominator_total, outstanding, rate):
	"""Pure: incentive that the unpaid part of the invoice would earn."""
	if flt(denominator_total) <= 0:
		return 0.0
	return receipt_earning(net_total, rate, min(max(flt(outstanding), 0) / flt(denominator_total), 1))


def get_data(filters, brackets):
	query = {"docstatus": 1, "is_return": 0, "incentive_policy": ("is", "set"), **common_filters({"company": filters.get("company")}, "posting_date")}
	if filters.get("client_site"):
		query["customer"] = filters.client_site
	invoices = frappe.get_all(SI, filters=query, fields=["name", "customer", "posting_date", "grand_total", "net_total", "outstanding_amount", "incentive_rate"], order_by="posting_date, name")
	if not invoices:
		return []
	names = [i.name for i in invoices]
	returns = {}
	for r in frappe.get_all(SI, filters={"return_against": ("in", names), "is_return": 1, "docstatus": 1}, fields=["return_against", "net_total", "grand_total"]):
		t = returns.setdefault(r.return_against, [0.0, 0.0])
		t[0] += r.net_total
		t[1] += r.grand_total
	awaiting = {}
	for e in frappe.get_all(ENTRY, filters={"sales_invoice": ("in", names), "status": "Awaiting Clearance"}, fields=["sales_invoice", "amount_settled"]):
		awaiting[e.sales_invoice] = awaiting.get(e.sales_invoice, 0) + flt(e.amount_settled)
	on = as_of(filters)
	rows = []
	for inv in invoices:
		ret_net, ret_grand = returns.get(inv.name, [0.0, 0.0])
		pending = pending_incentive(max(inv.net_total + ret_net, 0), inv.grand_total + ret_grand, inv.outstanding_amount, inv.incentive_rate)
		if pending <= 0 and not awaiting.get(inv.name):
			continue
		age = days_between(inv.posting_date, on)
		rows.append({"sales_invoice": inv.name, "client_site": inv.customer, "posting_date": inv.posting_date, "age": age, "grand_total": inv.grand_total,
			"outstanding": inv.outstanding_amount, "awaiting": awaiting.get(inv.name, 0), "pending": pending,
			**bracket_cells(sum_by_bracket([(age, pending)], brackets), brackets)})
	if rows:
		keys = ["grand_total", "outstanding", "awaiting", "pending"] + [f"b_{i}" for i in range(len(brackets))]
		rows.append({"client_site": frappe._("Total"), **{k: sum(r.get(k, 0) for r in rows) for k in keys}})
	return rows
