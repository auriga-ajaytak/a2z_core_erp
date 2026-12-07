"""Pick the policy on a Sales Invoice and freeze its rate and team (UC-B01..B03, B05)."""

import frappe
from frappe.utils import flt, getdate

from a2z_core_erp.a2z_core_erp.sales_incentive.settings import is_incentive_enabled

TEAM_FIELDS = (
	"member_type",
	"employee",
	"supplier",
	"member_name",
	"assigned_as",
	"allocation_percent",
	"active",
	"effective_from",
	"effective_to",
)
SNAPSHOT_FIELDS = (
	"incentive_policy",
	"incentive_referred_by",
	"incentive_internal_eligible",
	"incentive_rate",
	"incentive_base",
	"incentive_pool",
)


def freeze_policy_on_invoice(doc, method=None):
	"""Sales Invoice validate: copy the active policy while the invoice is a draft.

	Once submitted the copy is locked, so later policy edits never reach the invoice.
	"""
	before = doc.get_doc_before_save()
	if before and before.docstatus == 1:
		return
	if doc.is_return or not is_incentive_enabled():
		clear_snapshot(doc)
		return
	policy = find_policy(doc.company, doc.customer, doc.posting_date)
	if not policy:
		clear_snapshot(doc)
		return
	apply_policy(doc, policy)


def find_policy(company, customer, posting_date):
	"""Active policy of the Entity and Client Site whose period covers the posting date."""
	posting_date = getdate(posting_date)
	candidates = frappe.get_all(
		"Sales Incentive Policy",
		filters={
			"entity": company,
			"client_site": customer,
			"status": "Active",
			"effective_from": ("<=", posting_date),
		},
		fields=["name", "effective_to"],
		order_by="effective_from desc",
	)
	for row in candidates:
		if not row.effective_to or getdate(row.effective_to) >= posting_date:
			return row.name
	return None


def apply_policy(doc, policy_name):
	policy = frappe.get_doc("Sales Incentive Policy", policy_name)
	doc.incentive_policy = policy.name
	doc.incentive_referred_by = policy.referred_by
	doc.incentive_internal_eligible = 1 if policy.internal_team_eligible else 0
	doc.incentive_rate = policy.net_commission_rate
	doc.incentive_base = flt(doc.net_total, 2)
	doc.incentive_pool = flt(doc.incentive_base * flt(policy.net_commission_rate) / 100, 2)
	doc.set("incentive_team", [])
	for row in policy.commission_team:
		if row.active:
			doc.append("incentive_team", {f: row.get(f) for f in TEAM_FIELDS})


def clear_snapshot(doc):
	for field in SNAPSHOT_FIELDS:
		doc.set(field, None)
	doc.set("incentive_team", [])
