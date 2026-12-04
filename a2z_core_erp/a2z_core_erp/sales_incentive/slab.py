"""Fee slab matrix: validation and rate lookup (UC-A01, A09)."""

import frappe
from frappe import _
from frappe.utils import flt

INF = float("inf")


def get_min_fee():
	"""First slab must start here: the Exception Fee Below value in General Settings (5 at first)."""
	return flt(frappe.db.get_single_value("General Settings", "si_exception_fee_below")) or 5


def validate_slabs(matrix):
	slabs = matrix.get("slabs") or []
	if not slabs:
		frappe.throw(_("Add at least one slab."))
	spans = []
	for row in slabs:
		end = flt(row.fee_to) if row.fee_to else INF
		if flt(row.fee_from) < 0 or flt(row.internal_rate) < 0 or flt(row.external_rate) < 0:
			frappe.throw(_("Row {0}: fees and rates cannot be negative.").format(row.idx))
		if end <= flt(row.fee_from):
			frappe.throw(_("Row {0}: Fee To must be greater than Fee From.").format(row.idx))
		spans.append((flt(row.fee_from), end, row.idx))
	spans.sort()
	minimum = get_min_fee()
	if spans[0][0] != minimum:
		frappe.throw(_("The first slab must start at {0}%.").format(minimum))
	for (_s1, e1, i1), (s2, _e2, i2) in zip(spans, spans[1:]):
		if s2 < e1:
			frappe.throw(_("Slab rows {0} and {1} overlap.").format(i1, i2))
		if s2 > e1:
			frappe.throw(_("There is a gap between slab rows {0} and {1}.").format(i1, i2))
	if any(e == INF for _s, e, _i in spans[:-1]):
		frappe.throw(_("Only the last slab can be open-ended."))


def get_matrix_for(date):
	"""The matrix with the latest Effective From on or before the date."""
	return frappe.db.get_value(
		"Incentive Slab Matrix",
		{"effective_from": ("<=", date)},
		"name",
		order_by="effective_from desc",
	)


def get_rate(matrix_name, fee, referred_by):
	"""Net commission rate for the fee from the matrix, or None if no slab covers it."""
	column = "internal_rate" if referred_by == "Internal" else "external_rate"
	slabs = frappe.get_all(
		"Incentive Slab",
		filters={"parent": matrix_name, "parenttype": "Incentive Slab Matrix"},
		fields=["fee_from", "fee_to", column],
	)
	fee = flt(fee)
	for slab in slabs:
		if flt(slab.fee_from) <= fee and (not slab.fee_to or fee < flt(slab.fee_to)):
			return flt(slab[column])
	return None


@frappe.whitelist()
def get_exception_fee():
	"""Exception Fee Below (%) for forms; General Settings itself is System Manager only."""
	return get_min_fee()
