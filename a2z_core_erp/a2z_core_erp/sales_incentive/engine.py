"""Recalculate what each member has earned on an invoice and save only the difference.

Idempotent: running it twice never creates duplicates (UC-B06, B07, F-series reversals).
"""

import frappe
from frappe import _
from frappe.utils import flt, getdate

from a2z_core_erp.a2z_core_erp.sales_incentive.calculator import (
	member_reason,
	realisation_shares,
	receipt_earning,
	split_among_members,
)

EPS = 0.004


def recalculate_invoice(sales_invoice):
	"""Bring the ledger of one invoice in line with its Realisation Entries."""
	si = frappe.db.get_value(
		"Sales Invoice",
		sales_invoice,
		[
			"name", "company", "customer", "docstatus", "net_total", "grand_total", "incentive_policy",
			"incentive_rate", "incentive_internal_eligible", "incentive_referred_by", "is_return",
		],
		as_dict=True,
		for_update=True,
	)
	if not si or not si.incentive_policy or si.is_return:
		return 0
	team = frappe.get_all(
		"Sales Invoice Incentive Member",
		filters={"parent": sales_invoice, "parenttype": "Sales Invoice"},
		fields=["*"],
		order_by="idx",
	)
	entries = frappe.get_all(
		"Incentive Realisation Entry",
		filters={"sales_invoice": sales_invoice},
		fields=["name", "status", "amount_received", "realisation_date", "creation"],
		order_by="realisation_date asc, creation asc",
	)
	if not team or not entries:
		return 0

	base, denominator = _adjusted_figures(si)
	live = si.docstatus == 1
	received = [flt(e.amount_received) if live and e.status == "Realised" else 0 for e in entries]
	shares = realisation_shares(received, denominator)
	employees = _employee_info([m.employee for m in team if m.employee])
	existing = _existing_ledger(sales_invoice)

	created = 0
	for entry, share in zip(entries, shares):
		on_date = getdate(entry.realisation_date) if entry.realisation_date else None
		earning = receipt_earning(base, si.incentive_rate, share) if on_date else 0
		members = [_member_view(m, on_date, employees, si) for m in team]
		amounts = split_among_members(earning, members) if on_date else [0.0] * len(members)
		for member, view, amount in zip(team, members, amounts):
			key = (entry.name, member.member_type, member.employee or member.supplier)
			created += _write_difference(si, entry, member, view, amount, existing.get(key))
	return created


def _adjusted_figures(si):
	"""Adjusted Base and the ratio denominator after Credit Notes (UC-C06)."""
	returns = frappe.get_all(
		"Sales Invoice",
		filters={"return_against": si.name, "is_return": 1, "docstatus": 1},
		fields=["net_total", "grand_total"],
	)
	base = flt(si.net_total) + sum(flt(r.net_total) for r in returns)  # credit notes are negative
	denominator = flt(si.grand_total) + sum(flt(r.grand_total) for r in returns)
	return max(base, 0), max(denominator, 0)


def _employee_info(employees):
	if not employees:
		return {}
	rows = frappe.get_all(
		"Employee",
		filters={"name": ("in", list(set(employees)))},
		fields=["name", "status", "relieving_date"],
	)
	return {r.name: r for r in rows}


def _member_view(member, on_date, employees, si):
	view = {
		"allocation_percent": member.allocation_percent,
		"reason": None,
		"exited": False,
	}
	if on_date is None:
		return view
	info = employees.get(member.employee)
	view["exited"] = bool(info and info.status == "Left")
	view["reason"] = member_reason(
		member,
		on_date,
		exited_on=getdate(info.relieving_date) if info and info.relieving_date else None,
		left=bool(info and info.status == "Left"),
		internal_allowed=not (si.incentive_referred_by == "External" and not si.incentive_internal_eligible),
	)
	return view


def _existing_ledger(sales_invoice):
	"""Sum and rows already in the ledger per (entry, member)."""
	rows = frappe.get_all(
		"Incentive Ledger",
		filters={"sales_invoice": sales_invoice},
		fields=["name", "realisation_entry", "member_type", "employee", "supplier", "amount", "status"],
	)
	result = {}
	for r in rows:
		key = (r.realisation_entry, r.member_type, r.employee or r.supplier)
		slot = result.setdefault(key, {"total": 0.0, "rows": []})
		slot["total"] += flt(r.amount)
		slot["rows"].append(r)
	return result


def _write_difference(si, entry, member, view, target, slot):
	"""Insert one ledger row for the difference between target and what is already saved."""
	current = flt(slot["total"]) if slot else 0.0
	diff = flt(target - current, 2)
	reason = view["reason"]
	if abs(diff) < EPS:
		# first time a member who cannot earn is seen on a realised receipt: leave a zero row
		if slot or not reason or entry.status != "Realised":
			return 0
		diff, status = 0, "Not Eligible"
	elif diff > 0:
		status = "Earned"
	else:
		status, reason = _minus_row_status(slot, target, reason)
	full_and_final = int(status == "Clawback Pending" and bool(view.get("exited")))
	if full_and_final:
		reason = _("{0} For Full and Final.").format(reason or "")
	frappe.get_doc(
		{
			"doctype": "Incentive Ledger",
			"company": si.company,
			"client_site": si.customer,
			"sales_invoice": si.name,
			"realisation_entry": entry.name,
			"realisation_date": entry.realisation_date,
			"member_type": member.member_type,
			"employee": member.employee,
			"supplier": member.supplier,
			"member_name": member.member_name,
			"assigned_as": member.assigned_as,
			"allocation_percent": member.allocation_percent,
			"amount": diff,
			"status": status,
			"reason": reason,
			"for_full_and_final": full_and_final,
		}
	).insert(ignore_permissions=True)
	return 1


def _minus_row_status(slot, target, reason):
	"""Status of a minus row.

	Earlier rows not yet in a payout batch: a full reversal marks the earning and the minus
	row Reversed; a partial cut stays a negative Earned row so the batch nets it.
	Earlier rows already processed: the minus row is a Clawback Pending to recover later.
	"""
	reason = reason or "Receipt no longer counts or invoice base reduced"
	unprocessed = all(r.status in ("Earned", "Not Eligible", "Reversed") for r in slot["rows"])
	if not unprocessed:
		return "Clawback Pending", reason
	if target < EPS:
		names = [r.name for r in slot["rows"] if r.status == "Earned"]
		if names:
			frappe.db.set_value("Incentive Ledger", {"name": ("in", names)}, "status", "Reversed")
		return "Reversed", reason
	return "Earned", reason
