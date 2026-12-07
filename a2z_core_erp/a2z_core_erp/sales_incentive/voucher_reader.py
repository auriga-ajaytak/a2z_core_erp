"""Read a Payment Entry or Journal Entry into plain "receipt facts" (UC-C01..C15).

Facts say, for each incentive invoice, how much the voucher settled, how much real money
reached an eligible account and which deductions were lost. Nothing is written here.

facts = {voucher_type, voucher, docstatus, company, posting_date, clearance_date, account,
         account_type, customer, lines: {invoice or None: {settled, received, deductions}},
         exception: str | None, review: bool}
"""

import json

import frappe
from frappe import _
from frappe.utils import flt

from a2z_core_erp.a2z_core_erp.sales_incentive.settings import get_deduction_map, get_eligible_accounts

PE, JE = "Payment Entry", "Journal Entry"
SET_OFF = "Set-off"


# ---- pure apportioning (tested with the design's numbers) ----


def apportion_payment(allocations, credit_note_total, deductions):
	"""Share one Payment Entry across the invoices it settles.

	allocations: {invoice: allocated amount} for every invoice on the payment.
	credit_note_total: positive total of credit notes netted on the payment.
	deductions: [{"type", "account", "amount"}] for the whole payment.
	Money received for an invoice = allocated x (all - credit notes - deductions) / all.
	"""
	total = sum(allocations.values())
	lost = sum(d["amount"] for d in deductions)
	factor = max(total - flt(credit_note_total) - lost, 0) / total if total > 0 else 0
	result = {}
	for invoice, amount in allocations.items():
		share = amount / total if total else 0
		result[invoice] = {
			"settled": flt(amount, 2),
			"received": flt(min(amount * factor, amount), 2),
			"deductions": [{**d, "amount": flt(d["amount"] * share, 2)} for d in deductions],
		}
	return result


def apportion_journal(settled, bank_total, deductions):
	"""Share the bank debit of a Journal Entry across the invoices it settles, by settled amount."""
	total = sum(settled.values())
	result = {}
	for invoice, amount in settled.items():
		share = amount / total if total else 0
		result[invoice] = {
			"settled": flt(amount, 2),
			"received": flt(min(bank_total * share, amount), 2),
			"deductions": [{**d, "amount": flt(d["amount"] * share, 2)} for d in deductions],
		}
	return result


# ---- readers ----


def read_voucher(voucher_type, name):
	if voucher_type == PE:
		return read_payment_entry(name)
	if voucher_type == JE:
		return read_journal_entry(name)
	return None


def _facts(voucher_type, row, account=None):
	return {
		"voucher_type": voucher_type,
		"voucher": row.name,
		"docstatus": row.docstatus,
		"company": row.company,
		"posting_date": row.posting_date,
		"clearance_date": row.clearance_date,
		"account": account,
		"account_type": frappe.db.get_value("Account", account, "account_type") if account else None,
		"customer": None,
		"lines": {},
		"exception": None,
		"review": False,
	}


def _incentive_invoices(names):
	if not names:
		return set()
	return set(
		frappe.get_all(
			"Sales Invoice",
			filters={"name": ("in", list(names)), "incentive_policy": ("is", "set")},
			pluck="name",
		)
	)


def _unmapped_message(accounts):
	return _("Deduction account {0} is not in the Deduction Account Map.").format(", ".join(sorted(accounts)))


def read_payment_entry(name):
	pe = frappe.db.get_value(
		PE,
		name,
		["name", "docstatus", "payment_type", "party_type", "party", "paid_to", "posting_date", "clearance_date", "company"],
		as_dict=True,
	)
	if not pe or pe.payment_type != "Receive" or pe.party_type != "Customer":
		return None
	facts = _facts(PE, pe, pe.paid_to)
	facts["customer"] = pe.party
	if pe.docstatus != 1:
		return facts
	refs = frappe.get_all(
		"Payment Entry Reference",
		filters={"parent": name, "reference_doctype": "Sales Invoice"},
		fields=["reference_name", "allocated_amount"],
	)
	allocations, credit_notes = {}, 0.0
	for r in refs:
		if flt(r.allocated_amount) > 0:
			allocations[r.reference_name] = allocations.get(r.reference_name, 0) + flt(r.allocated_amount)
		else:
			credit_notes += abs(flt(r.allocated_amount))
	incentive = _incentive_invoices(allocations)
	if not incentive:
		return facts
	deductions, unmapped = _payment_deductions(name)
	shared = apportion_payment(allocations, credit_notes, deductions)
	allocated_on = allocation_dates(PE, name, incentive)
	facts["lines"] = {i: {**shared[i], "allocated_on": allocated_on.get(i)} for i in incentive}
	facts["review"] = len(allocations) > 1
	if unmapped:
		facts["exception"] = _unmapped_message(unmapped)
	return facts


def allocation_dates_from_versions(versions, table_field, invoices):
	"""Date each invoice was added to the voucher after it was first saved (UC-C10).

	versions: [(created_on, version data as dict)]. When Payment Reconciliation allocates an
	advance, the voucher gets a new row for the invoice, and that change is logged as a Version.
	A row saved together with its voucher shows up in no Version, so direct payments return {}.
	"""
	found = {}
	for created_on, data in versions:
		for added in data.get("added") or []:
			if len(added) == 2 and added[0] == table_field and added[1].get("reference_name") in invoices:
				invoice = added[1]["reference_name"]
				found[invoice] = max(found.get(invoice, created_on.date()), created_on.date())
	return found


def allocation_dates(voucher_type, name, invoices):
	rows = frappe.get_all("Version", filters={"ref_doctype": voucher_type, "docname": name}, fields=["creation", "data"])
	versions = []
	for r in rows:
		try:
			versions.append((r.creation, json.loads(r.data or "{}")))
		except ValueError:
			continue
	return allocation_dates_from_versions(versions, "references" if voucher_type == PE else "accounts", set(invoices))


def _payment_deductions(name):
	rows = frappe.get_all("Payment Entry Deduction", filters={"parent": name}, fields=["account", "amount"])
	mapping, deductions, unmapped = get_deduction_map(), [], set()
	for r in rows:
		if r.account in mapping:
			deductions.append({"type": mapping[r.account], "account": r.account, "amount": abs(flt(r.amount))})
		else:
			unmapped.add(r.account)
	return deductions, unmapped


def read_journal_entry(name):
	je = frappe.db.get_value(JE, name, ["name", "docstatus", "posting_date", "clearance_date", "company"], as_dict=True)
	if not je:
		return None
	rows = frappe.get_all(
		"Journal Entry Account",
		filters={"parent": name},
		fields=["account", "party_type", "party", "debit", "credit", "reference_type", "reference_name"],
		order_by="idx",
	)
	credits = [r for r in rows if r.party_type == "Customer" and flt(r.credit) > 0]
	if not credits:
		return None
	eligible = get_eligible_accounts()
	bank_rows = [r for r in rows if flt(r.debit) > 0 and r.account in eligible]
	bank_total = sum(flt(r.debit) for r in bank_rows)
	account = max(bank_rows, key=lambda r: flt(r.debit)).account if bank_rows else None
	facts = _facts(JE, je, account)
	facts["customer"] = credits[0].party
	if je.docstatus != 1:
		return facts
	settled = {}
	for r in credits:
		if r.reference_type == "Sales Invoice" and r.reference_name:
			settled[r.reference_name] = settled.get(r.reference_name, 0) + flt(r.credit)
	incentive = _incentive_invoices(settled)
	if not incentive:
		return _unreferenced(facts, credits, bank_total)
	deductions, unmapped = _journal_deductions(rows, eligible)
	shared = apportion_journal({i: settled[i] for i in incentive}, bank_total, deductions)
	allocated_on = allocation_dates(JE, name, incentive)
	facts["lines"] = {i: {**line, "allocated_on": allocated_on.get(i)} for i, line in shared.items()}
	facts["review"] = len(settled) > 1
	if unmapped:
		facts["exception"] = _unmapped_message(unmapped)
	elif not bank_rows and deductions:
		# nothing reached an eligible account (for example set-off against payables): the settled amount lapses
		facts["lapse_only"] = True
	elif not bank_rows:
		facts["exception"] = _("No debit on an Eligible Receipt Account was found on this Journal Entry.")
	return facts


def _journal_deductions(rows, eligible):
	"""Debit lines that are not money received: mapped deductions, or Set-off against payables."""
	mapping, deductions, unmapped = get_deduction_map(), [], set()
	for r in rows:
		if flt(r.debit) <= 0 or r.account in eligible or r.party_type == "Customer":
			continue
		if r.account in mapping:
			deductions.append({"type": mapping[r.account], "account": r.account, "amount": flt(r.debit)})
		elif r.party_type == "Supplier" or frappe.db.get_value("Account", r.account, "account_type") == "Payable":
			deductions.append({"type": SET_OFF, "account": r.account, "amount": flt(r.debit)})
		else:
			unmapped.add(r.account)
	return deductions, unmapped


def _unreferenced(facts, credits, bank_total):
	"""A receipt with no invoice reference waits in the exception queue (UC-C11)."""
	if bank_total <= 0 or any(r.reference_name for r in credits):
		return None
	if not frappe.db.exists("Sales Incentive Policy", {"client_site": facts["customer"], "status": "Active"}):
		return None
	settled = sum(flt(r.credit) for r in credits)
	facts["lines"] = {None: {"settled": flt(settled, 2), "received": 0, "deductions": []}}
	facts["exception"] = _("Unreferenced Receipt: reference the Sales Invoice on this Journal Entry or reconcile it to the invoice.")
	facts["review"] = True
	return facts
