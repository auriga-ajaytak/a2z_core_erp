"""Turn Payment Entries and Journal Entries into Realisation Entries (UC-C01..C15).

Money counts only when it reaches an eligible account. A bank receipt counts on its
clearance date, a cash receipt on the voucher date; an advance allocated later counts on
the later of that date and the allocation date. Deductions, TDS, set-off and write-offs
never count.
"""

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.utils import getdate

from a2z_core_erp.a2z_core_erp.sales_incentive.engine import recalculate_invoice
from a2z_core_erp.a2z_core_erp.sales_incentive.settings import get_eligible_accounts, has_incentive_role
from a2z_core_erp.a2z_core_erp.sales_incentive.voucher_reader import JE, PE, read_voucher

ENTRY = "Incentive Realisation Entry"


# ---- hook entry points: never block the voucher if the incentive side fails ----


def on_payment_entry(doc, method=None):
	_safely(sync_voucher, PE, doc.name)


def on_journal_entry(doc, method=None):
	_safely(sync_voucher, JE, doc.name)


def on_bank_transaction(doc, method=None):
	for row in doc.get("payment_entries") or []:
		if row.payment_document in (PE, JE) and row.payment_entry:
			_safely(sync_voucher, row.payment_document, row.payment_entry)


def on_credit_note(doc, method=None):
	"""A credit note lowers the base and the ratio denominator of its invoice (UC-C06, F03)."""
	if doc.is_return and doc.return_against:
		_safely(recalculate_invoice, doc.return_against)


def _safely(fn, *args):
	frappe.db.savepoint("incentive_sync")
	try:
		fn(*args)
	except Exception:
		frappe.db.rollback(save_point="incentive_sync")
		frappe.log_error("Sales Incentive: realisation sync failed", frappe.get_traceback())


# ---- core ----


def sync_voucher(voucher_type, name):
	"""Create or update the Realisation Entries of one receipt voucher, then recalculate."""
	facts = read_voucher(voucher_type, name)
	existing = {
		e.sales_invoice: e
		for e in frappe.get_all(ENTRY, filters={"source_voucher_type": voucher_type, "source_voucher": name}, fields=["name", "sales_invoice"])
	}
	if facts is None and not existing:
		return
	lines = facts["lines"] if facts and facts["docstatus"] == 1 else {}
	touched = {i for i in set(existing) | set(lines) if i}
	if lines:
		eligible = get_eligible_accounts()
		for invoice, line in lines.items():
			_upsert(facts, invoice, line, existing.get(invoice), eligible)
	for invoice, entry in existing.items():
		if invoice not in lines:
			_reverse(entry, reconciled=bool(lines) and invoice is None)
	for invoice in touched:
		recalculate_invoice(invoice)


def sync_payment_entry(pe_name):
	sync_voucher(PE, pe_name)


def _reverse(entry, reconciled=False):
	values = {"status": "Reversed"}
	if reconciled:
		values["exception_reason"] = _("Reconciled to a Sales Invoice.")
	frappe.db.set_value(ENTRY, entry.name, values)


def _upsert(facts, invoice, line, entry, eligible):
	values = entry_values(facts, line, eligible, line.get("allocated_on"))
	doc = frappe.get_doc(ENTRY, entry.name) if entry else frappe.new_doc(ENTRY)
	company, customer = facts["company"], facts["customer"]
	if invoice:
		company, customer = frappe.db.get_value("Sales Invoice", invoice, ["company", "customer"])
	doc.update(
		{
			"sales_invoice": invoice,
			"company": company,
			"client_site": customer,
			"source_voucher_type": facts["voucher_type"],
			"source_voucher": facts["voucher"],
			"receiving_account": facts["account"],
			"clearance_date": facts["clearance_date"],
			**values,
		}
	)
	doc.set("deductions", [{"deduction_type": d["type"], "deduction_account": d["account"], "amount_lost": d["amount"]} for d in line["deductions"]])
	doc.save(ignore_permissions=True)


def entry_values(facts, line, eligible, allocated_on=None):
	"""Status, amounts and realisation date of one entry (pure apart from the arguments)."""
	base = {
		"amount_settled": line["settled"],
		"amount_received": 0,
		"review_needed": 1 if facts["review"] else 0,
		"exception_reason": None,
		"realisation_date": None,
	}
	if facts["exception"]:
		return {**base, "status": "Exception", "review_needed": 1, "exception_reason": facts["exception"]}
	if facts.get("lapse_only"):
		return {**base, "status": "Realised", "amount_received": 0, "realisation_date": facts["posting_date"]}
	if facts["account"] not in eligible:
		return {**base, "status": "Exception", "review_needed": 1,
			"exception_reason": _("Receiving account {0} is not in Eligible Receipt Accounts, so the receipt counts as lost.").format(facts["account"])}
	if facts["account_type"] == "Cash":
		on = facts["posting_date"]
	else:
		on = facts["clearance_date"]
	if not on:
		return {**base, "status": "Awaiting Clearance"}
	if allocated_on and getdate(allocated_on) > getdate(on):
		on = allocated_on
	return {**base, "status": "Realised", "amount_received": line["received"], "realisation_date": on}


# ---- safety net: daily job and manual button ----


def pending_vouchers():
	"""Vouchers to re-check: entries still waiting, and receipts that never got an entry."""
	found = set()
	for e in frappe.get_all(
		ENTRY, filters={"status": ("in", ("Awaiting Clearance", "Exception"))}, fields=["source_voucher_type", "source_voucher"]
	):
		if e.source_voucher_type in (PE, JE):
			found.add((e.source_voucher_type, e.source_voucher))
	found |= _missing(PE, "Payment Entry Reference", "Payment Entry")
	found |= _missing(JE, "Journal Entry Account", "Journal Entry")
	return sorted(found)


def _missing(voucher_type, child, parent):
	ref, si, voucher, ent = (DocType(n) for n in (child, "Sales Invoice", parent, ENTRY))
	reference_type = ref.reference_doctype if voucher_type == PE else ref.reference_type
	rows = (
		frappe.qb.from_(ref)
		.join(si).on(ref.reference_name == si.name)
		.join(voucher).on(ref.parent == voucher.name)
		.left_join(ent).on((ent.source_voucher == voucher.name) & (ent.sales_invoice == si.name))
		.select(voucher.name)
		.distinct()
		.where(
			(reference_type == "Sales Invoice")
			& (si.incentive_policy.isnotnull())
			& (si.incentive_policy != "")
			& (voucher.docstatus == 1)
			& ent.name.isnull()
		)
		.run(pluck=True)
	)
	return {(voucher_type, n) for n in rows}


def check_pending_realisations():
	"""Daily job: catch clearance dates set straight in the database, advances allocated later
	and entries that can now be resolved. The scheduler commits by itself."""
	count = 0
	for voucher_type, name in pending_vouchers():
		_safely(sync_voucher, voucher_type, name)
		count += 1
	return count


@frappe.whitelist()
def run_realisation_check():
	"""Button on the Realisation Entry list for Finance."""
	if not (has_incentive_role("Incentive Finance") or has_incentive_role("Incentive Admin")):
		frappe.throw(_("Only Incentive Finance or Incentive Admin can run the realisation check."), frappe.PermissionError)
	return check_pending_realisations()
