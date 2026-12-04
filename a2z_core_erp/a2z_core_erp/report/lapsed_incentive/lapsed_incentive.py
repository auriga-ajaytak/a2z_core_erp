"""Lapsed Incentive (UC-G05): incentive lost because part of a receipt went to deductions, aged from the realisation date."""

import frappe
from frappe.utils import flt

from a2z_core_erp.a2z_core_erp.sales_incentive.calculator import receipt_earning
from a2z_core_erp.a2z_core_erp.sales_incentive.report_utils import (
	as_of, bracket_cells, bracket_columns, check_access, col, common_filters, days_between, get_brackets, sum_by_bracket,
)

ENTRY, SI, DEDUCTION = "Incentive Realisation Entry", "Sales Invoice", "Incentive Realisation Deduction"


def execute(filters=None):
	check_access()
	filters = frappe._dict(filters or {})
	brackets = get_brackets(filters.get("ageing_style"))
	return get_columns(brackets), get_data(filters, brackets)


def get_columns(brackets):
	return [
		col("Realisation Entry", "entry", "Link", ENTRY, 130), col("Sales Invoice", "sales_invoice", "Link", SI, 150),
		col("Client Site", "client_site", "Link", "Customer", 160), col("Realisation Date", "realisation_date", "Date", width=105),
		col("Age (days)", "age", "Int", width=80), col("Amount Lost", "lost", "Currency", width=110), col("Lost To", "lost_to", width=200),
		col("Incentive Lapsed", "lapsed", "Currency", width=115), *bracket_columns(brackets),
	]


def lapsed_incentive(net_total, denominator_total, rate, lost):
	"""Pure: incentive that the lost amount would have earned."""
	if flt(denominator_total) <= 0 or flt(lost) <= 0:
		return 0.0
	return receipt_earning(net_total, rate, min(flt(lost) / flt(denominator_total), 1))


def get_data(filters, brackets):
	query = {"status": ("in", ("Realised", "Exception")), **common_filters(filters, "realisation_date")}
	entries = frappe.get_all(ENTRY, filters=query, fields=["name", "sales_invoice", "client_site", "realisation_date"], order_by="realisation_date, creation")
	if not entries:
		return []
	lost, lost_to = {}, {}
	for d in frappe.get_all(DEDUCTION, filters={"parent": ("in", [e.name for e in entries])}, fields=["parent", "deduction_type", "amount_lost"]):
		lost[d.parent] = lost.get(d.parent, 0) + flt(d.amount_lost)
		lost_to.setdefault(d.parent, []).append(f"{d.deduction_type} {flt(d.amount_lost):,.2f}")
	invoices = {i.name: i for i in frappe.get_all(SI, filters={"name": ("in", list({e.sales_invoice for e in entries if e.sales_invoice}))}, fields=["name", "net_total", "grand_total", "incentive_rate"])}
	on, rows = as_of(filters), []
	for e in entries:
		inv = invoices.get(e.sales_invoice)
		if not inv or lost.get(e.name, 0) <= 0:
			continue
		amount = lapsed_incentive(inv.net_total, inv.grand_total, inv.incentive_rate, lost[e.name])
		age = days_between(e.realisation_date, on)
		rows.append({"entry": e.name, "sales_invoice": e.sales_invoice, "client_site": e.client_site, "realisation_date": e.realisation_date, "age": age,
			"lost": lost[e.name], "lost_to": ", ".join(lost_to[e.name]), "lapsed": amount, **bracket_cells(sum_by_bracket([(age, amount)], brackets), brackets)})
	if rows:
		keys = ["lost", "lapsed"] + [f"b_{i}" for i in range(len(brackets))]
		rows.append({"client_site": frappe._("Total"), **{k: sum(r.get(k, 0) for r in rows) for k in keys}})
	return rows
