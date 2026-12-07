"""Commission Team rules on a Sales Incentive Policy (UC-A02..A06, A11)."""

import frappe
from frappe import _
from frappe.utils import flt, getdate


def validate_team(doc):
	rows = doc.get("commission_team") or []
	_set_defaults(doc, rows)
	_validate_row_dates(rows)
	_validate_members(doc, rows)
	_validate_policy_type(doc, rows)
	_validate_allocation(rows)
	_validate_approval_notes(doc, rows)


def _set_defaults(doc, rows):
	names = _names(rows)
	for row in rows:
		if not row.effective_from:
			row.effective_from = doc.effective_from
		row.member_name = names.get(row.employee if row.member_type == "Internal" else row.supplier)


def _names(rows):
	employees = [r.employee for r in rows if r.member_type == "Internal" and r.employee]
	suppliers = [r.supplier for r in rows if r.member_type == "External" and r.supplier]
	names = {}
	if employees:
		names.update(frappe.get_all("Employee", filters={"name": ("in", employees)}, fields=["name", "employee_name"], as_list=True))
	if suppliers:
		names.update(frappe.get_all("Supplier", filters={"name": ("in", suppliers)}, fields=["name", "supplier_name"], as_list=True))
	return names


def _validate_row_dates(rows):
	for row in rows:
		if row.effective_to and getdate(row.effective_to) < getdate(row.effective_from):
			frappe.throw(_("Row {0}: Effective To cannot be before Effective From.").format(row.idx))


def get_referral_groups():
	return frappe.get_all("Supplier Group", filters={"is_external_referral_group": 1}, pluck="name")


def _validate_members(doc, rows):
	employees = [r.employee for r in rows if r.member_type == "Internal" and r.employee]
	suppliers = [r.supplier for r in rows if r.member_type == "External" and r.supplier]
	emp_info = {}
	if employees:
		emp_info = {
			e.name: e
			for e in frappe.get_all("Employee", filters={"name": ("in", employees)}, fields=["name", "company", "status"])
		}
	sup_group = {}
	if suppliers:
		sup_group = dict(frappe.get_all("Supplier", filters={"name": ("in", suppliers)}, fields=["name", "supplier_group"], as_list=True))
	groups = set(get_referral_groups())
	for row in rows:
		if row.member_type == "Internal":
			info = emp_info.get(row.employee)
			if not info or info.company != doc.entity:
				frappe.throw(_("Row {0}: Employee must belong to Entity {1}.").format(row.idx, doc.entity))
			if row.active and info.status != "Active":
				frappe.throw(_("Row {0}: Employee {1} is not Active.").format(row.idx, row.employee))
		elif sup_group.get(row.supplier) not in groups:
			frappe.throw(_("Row {0}: Supplier must be in a Supplier Group marked as External Referral.").format(row.idx))
	_check_duplicate_members(rows)


def _check_duplicate_members(rows):
	seen = set()
	for row in rows:
		if not row.active:
			continue
		key = (row.member_type, row.employee or row.supplier)
		if key in seen:
			frappe.throw(_("Row {0}: this member is already in the team as Active.").format(row.idx))
		seen.add(key)


def _validate_policy_type(doc, rows):
	internal = [r for r in rows if r.member_type == "Internal"]
	external = [r for r in rows if r.member_type == "External"]
	if doc.referred_by == "Internal" and external:
		frappe.throw(_("An Internal policy can have employees only."))
	if doc.referred_by == "External":
		if not any(r.active for r in external):
			frappe.throw(_("An External policy must include the external referrer."))
		if internal and not doc.internal_team_eligible:
			frappe.throw(_("Internal members are allowed on an External policy only if Internal Team Eligible is ticked."))


def _validate_allocation(rows):
	active = [r for r in rows if r.active]
	if not active:
		frappe.throw(_("Add at least one Active team member."))
	total = sum(flt(r.allocation_percent) for r in active)
	if abs(total - 100) > 0.005:
		frappe.throw(_("Allocation of Active members must total 100%, it is {0}%.").format(flt(total, 2)))


def _validate_approval_notes(doc, rows):
	"""A row added after the policy is Active needs an Approval Note (UC-A11)."""
	before = doc.get_doc_before_save()
	if not before or before.status != "Active":
		return
	old = {r.name for r in before.get("commission_team") or []}
	for row in rows:
		if row.name not in old and not row.approval_note:
			frappe.throw(_("Row {0}: Approval Note is required for a member added after the policy is Active.").format(row.idx))
