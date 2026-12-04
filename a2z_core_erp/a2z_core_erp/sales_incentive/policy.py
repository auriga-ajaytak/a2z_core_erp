"""Sales Incentive Policy rules (UC-A03, A04, A07, A09)."""

import frappe
from frappe import _
from frappe.utils import flt, getdate

from a2z_core_erp.a2z_core_erp.sales_incentive.slab import get_matrix_for, get_min_fee, get_rate

OPEN_STATUSES = ("Draft", "Pending Approval", "Active")


def validate_dates(doc):
	if doc.effective_to and getdate(doc.effective_to) < getdate(doc.effective_from):
		frappe.throw(_("Effective To cannot be before Effective From."))


def validate_client_site(doc):
	entity = frappe.db.get_value("Customer", doc.client_site, "custom_entity")
	if entity and entity != doc.entity:
		frappe.throw(_("Client Site {0} belongs to Entity {1}, not {2}.").format(doc.client_site, entity, doc.entity))


def set_rate_and_exception(doc):
	"""Fee below the exception limit: admin enters the rate and the policy needs approval.

	Otherwise the rate always comes from the slab matrix.
	"""
	doc.is_exception = 1 if flt(doc.applied_management_fee) < get_min_fee() else 0
	if doc.is_exception:
		if not flt(doc.net_commission_rate):
			frappe.throw(_("Management fee is below {0}%. Enter the exception Net Commission Rate.").format(get_min_fee()))
		doc.matrix_used = None
		return
	matrix = get_matrix_for(doc.effective_from)
	if not matrix:
		frappe.throw(_("No Incentive Slab Matrix is effective on {0}.").format(doc.effective_from))
	rate = get_rate(matrix, doc.applied_management_fee, doc.referred_by)
	if rate is None:
		frappe.throw(_("No slab in matrix {0} covers a fee of {1}%.").format(matrix, doc.applied_management_fee))
	doc.matrix_used = matrix
	doc.net_commission_rate = rate


def validate_no_overlap(doc):
	"""One open policy per Entity and Client Site for any date range (UC-A07)."""
	others = frappe.get_all(
		"Sales Incentive Policy",
		filters={
			"entity": doc.entity,
			"client_site": doc.client_site,
			"status": ("in", OPEN_STATUSES),
			"name": ("!=", doc.name or ""),
		},
		fields=["name", "effective_from", "effective_to"],
	)
	start, end = getdate(doc.effective_from), getdate(doc.effective_to) if doc.effective_to else None
	for other in others:
		o_start = getdate(other.effective_from)
		o_end = getdate(other.effective_to) if other.effective_to else None
		if (end is None or o_start <= end) and (o_end is None or start <= o_end):
			frappe.throw(_("Policy {0} already covers this Client Site in an overlapping period.").format(other.name))


def validate_status_rules(doc):
	"""An exception policy needs an approval note before it becomes Active."""
	before = doc.get_doc_before_save()
	if not before or doc.status != "Active" or before.status == "Active":
		return
	if doc.is_exception and not doc.exception_approval_note:
		frappe.throw(_("Approval Note is required to activate an exception policy."))


@frappe.whitelist()
def save_approval_note(name: str, note: str):
	"""Store the Senior Management note before the Approve workflow action runs.

	apply_workflow reloads the document from the database, so the note typed in the
	Approve pop-up must be saved first.
	"""
	frappe.has_permission("Sales Incentive Policy", "write", name, throw=True)
	note = (note or "").strip()
	if not note:
		frappe.throw(_("Approval Note is required."))
	if frappe.db.get_value("Sales Incentive Policy", name, "status") != "Pending Approval":
		frappe.throw(_("The note can only be added while the policy is Pending Approval."))
	frappe.db.set_value("Sales Incentive Policy", name, "exception_approval_note", note)


@frappe.whitelist()
def get_stale_invoice_count(name: str):
	"""Submitted invoices that still use an older rate than the policy now has (UC-B03)."""
	frappe.has_permission("Sales Incentive Policy", "read", name, throw=True)
	rate = frappe.db.get_value("Sales Incentive Policy", name, "net_commission_rate")
	invoices = frappe.get_all("Sales Invoice", filters={"incentive_policy": name, "docstatus": 1}, fields=["incentive_rate"])
	return {"total": len(invoices), "older": sum(1 for i in invoices if abs(flt(i.incentive_rate) - flt(rate)) > 0.00005)}
