"""Reversals after payout: block cancelling a paid invoice, raise a Debit Note for a referrer (UC-F01..F07).

The ledger side of a reversal (Reversed / Clawback Pending minus rows) is written by engine.py.
"""

import frappe
from frappe import _
from frappe.utils import flt, today

from a2z_core_erp.a2z_core_erp.sales_incentive.booking import PI, _addresses

LEDGER = "Incentive Ledger"
CLAWBACK = "Clawback Pending"
PAID_STATUSES = ("Paid", CLAWBACK, "Recovered")


# ---- pure rule ----


def unrecovered_paid(rows):
	"""Incentive still standing as paid after clawbacks (UC-F04): paid earnings less clawbacks raised or recovered."""
	return flt(sum(flt(r["amount"]) for r in rows if r["status"] in PAID_STATUSES), 2)


# ---- cancel guard ----


def block_cancel_if_paid(doc, method=None):
	"""A Sales Invoice whose incentive has been paid cannot be cancelled until a clawback covers it."""
	if doc.get("is_return") or not doc.get("incentive_policy"):
		return
	rows = frappe.get_all(LEDGER, filters={"sales_invoice": doc.name}, fields=["status", "amount"])
	paid = unrecovered_paid(rows)
	if paid > 0.004:
		frappe.throw(
			_("Incentive of {0} on this invoice has already been paid. Cancel the receipt first so a clawback is raised, then cancel the invoice.").format(
				frappe.format(paid, {"fieldtype": "Currency"})
			),
			title=_("Incentive already paid"),
		)


# ---- debit note for a referrer ----


@frappe.whitelist()
def raise_debit_note(supplier: str, company: str):
	"""Draft Debit Note for a referrer's pending clawbacks when no later payout will net them (UC-F05)."""
	if not {"Incentive Finance", "Incentive Admin"} & set(frappe.get_roles()):
		frappe.throw(_("Only Incentive Finance can raise a Debit Note."), frappe.PermissionError)
	settings = frappe.get_doc("General Settings")
	for field, label in (("si_commission_expense_account", _("Commission Expense Account")), ("si_service_item", _("Service Item for Purchase Invoice"))):
		if not settings.get(field):
			frappe.throw(_("Set {0} in General Settings > Sales Incentive Parameters.").format(label))
	rows = frappe.get_all(
		LEDGER,
		filters={"supplier": supplier, "company": company, "member_type": "External", "status": CLAWBACK, "payout_batch": ("is", "not set")},
		fields=["name", "sales_invoice", "amount"],
	)
	total = flt(-sum(flt(r.amount) for r in rows), 2)
	if not rows or total <= 0:
		frappe.throw(_("{0} has no pending clawback to recover.").format(supplier))
	supplier_address, billing_address, tax_category = _addresses(supplier, company)
	customer = frappe.db.get_value("Sales Invoice", rows[0].sales_invoice, "customer")  # PI needs a customer project
	group = frappe.db.get_value("Customer", customer, "customer_group")
	cost_center = frappe.get_cached_value("Company", company, "cost_center")
	note = frappe.new_doc(PI)
	note.update(
		{
			"supplier": supplier, "company": company, "is_return": 1, "posting_date": today(), "bill_no": _("Incentive clawback"), "bill_date": today(),
			"cost_center": cost_center, "customer_project": customer, "client_group": group, "supplier_address": supplier_address, "billing_address": billing_address,
			"shipping_address": billing_address, "tax_category": tax_category, "incentive_booking": 1,
			"remarks": _("Debit Note for sales incentive clawback on {0}").format(", ".join(sorted({r.sales_invoice for r in rows}))),
		}
	)
	note.append("items", {
		"item_code": settings.si_service_item, "qty": -1, "rate": total, "expense_account": settings.si_commission_expense_account,
		"cost_center": cost_center, "customer_project": customer, "client_group": group, "description": _("Reversal of sales incentive already paid"),
	})
	note.insert(ignore_permissions=True)
	frappe.db.set_value(LEDGER, {"name": ("in", [r.name for r in rows])}, {"status": "Recovered", "booking_voucher_type": PI, "booking_voucher": note.name})
	return note.name


def on_debit_note_cancel(doc, method=None):
	"""Cancelling or deleting the Debit Note puts its clawbacks back to Clawback Pending."""
	if not (doc.get("is_return") and doc.get("incentive_booking")):
		return
	names = frappe.get_all(LEDGER, filters={"booking_voucher_type": PI, "booking_voucher": doc.name, "status": "Recovered"}, pluck="name")
	if names:
		frappe.db.set_value(LEDGER, {"name": ("in", names)}, {"status": CLAWBACK, "booking_voucher_type": None, "booking_voucher": None})
