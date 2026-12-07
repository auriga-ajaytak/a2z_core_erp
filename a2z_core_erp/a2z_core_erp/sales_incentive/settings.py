"""Sales Incentive Parameters tab of General Settings: validation and role-holder lookup."""

import frappe
from frappe import _

INCENTIVE_ROLES = (
	"Incentive Admin",
	"Incentive Senior Management",
	"Incentive Finance",
	"Incentive Approver",
)


def is_incentive_enabled():
	"""The master switch on General Settings.

	A site where General Settings was never saved after the switch was added has no stored value:
	that counts as enabled, so deploying the switch changes nothing until someone unticks it.
	"""
	table = frappe.qb.DocType("Singles")
	value = (
		frappe.qb.from_(table).select(table.value).where((table.doctype == "General Settings") & (table.field == "si_enabled")).run(pluck=True)
	)
	return not value or str(value[0]) not in ("0", "")


def validate_settings(doc, method=None):
	"""Validate the Sales Incentive Parameters fields of General Settings."""
	_check_duplicates(doc.get("si_eligible_receipt_accounts"), ("account",), _("Eligible Receipt Accounts"))
	_check_duplicates(doc.get("si_deduction_account_map"), ("account",), _("Deduction Account Map"))
	_check_duplicates(doc.get("si_role_holders"), ("user", "role"), _("Incentive Role Holders"))
	_validate_exception_fee(doc)
	_validate_cutoff(doc)
	_validate_ageing(doc.get("si_custom_ageing_brackets") or [])


def _check_duplicates(rows, keys, title):
	seen = set()
	for row in rows or []:
		key = tuple(row.get(k) for k in keys)
		if key in seen:
			frappe.throw(_("{0}: row {1} is a duplicate.").format(title, row.idx))
		seen.add(key)


def _validate_exception_fee(doc):
	value = doc.get("si_exception_fee_below")
	if not value:
		# Single DocType values saved before the field existed come back empty; use the default.
		doc.si_exception_fee_below = 5
	elif float(value) < 0:
		frappe.throw(_("Exception Fee Below (%) cannot be negative."))


def _validate_cutoff(doc):
	if doc.get("si_cutoff_rule") != "Fixed Day of Month":
		return
	day = doc.get("si_cutoff_day") or 0
	if not 1 <= int(day) <= 28:
		frappe.throw(_("Cut-off Day must be between 1 and 28."))


def _validate_ageing(rows):
	spans = []
	for row in rows:
		start = row.from_days or 0
		end = row.to_days
		if start < 0 or (end is not None and end != 0 and end < start):
			frappe.throw(_("Custom Ageing Brackets row {0}: To Days must not be below From Days.").format(row.idx))
		spans.append((start, end if end else float("inf"), row.idx))
	spans.sort()
	for (s1, e1, i1), (s2, _e2, i2) in zip(spans, spans[1:]):
		if s2 <= e1:
			frappe.throw(_("Custom Ageing Brackets rows {0} and {1} overlap.").format(i1, i2))


# Incentive roles that exist as Frappe Roles (needed by the Policy and Payout Batch workflows).
SYNCED_ROLES = INCENTIVE_ROLES


def sync_role_holders(doc, method=None):
	"""Give a synced role to users added to Incentive Role Holders and take it from users removed."""
	before = doc.get_doc_before_save()
	old_pairs = _pairs(before.get("si_role_holders") if before else [])
	new_pairs = _pairs(doc.get("si_role_holders"))
	to_add = _group_by_user(new_pairs - old_pairs)
	to_remove = _group_by_user(old_pairs - new_pairs)
	for user in set(to_add) | set(to_remove):
		if not frappe.db.exists("User", user):
			continue
		user_doc = frappe.get_doc("User", user)
		if to_add.get(user):
			user_doc.add_roles(*to_add[user])
		if to_remove.get(user):
			user_doc.remove_roles(*to_remove[user])


def _pairs(rows):
	return {(r.user, r.role) for r in rows or [] if r.user and r.role in SYNCED_ROLES}


def _group_by_user(pairs):
	grouped = {}
	for user, role in pairs:
		grouped.setdefault(user, []).append(role)
	return grouped


def get_role_holders(role):
	"""Users listed for an incentive role in General Settings (no Frappe Role is used)."""
	return frappe.get_all(
		"Incentive Role Holder",
		filters={"parent": "General Settings", "parenttype": "General Settings", "role": role},
		pluck="user",
	)


def has_incentive_role(role, user=None):
	"""True if the user is listed for the role in General Settings. System Manager is not implied."""
	return (user or frappe.session.user) in get_role_holders(role)


def get_eligible_accounts():
	"""Accounts whose receipts count as real money. If none are listed, every Bank account counts."""
	listed = frappe.get_all(
		"Incentive Eligible Account",
		filters={"parent": "General Settings", "parenttype": "General Settings"},
		pluck="account",
	)
	if listed:
		return set(listed)
	return set(frappe.get_all("Account", filters={"account_type": "Bank", "is_group": 0}, pluck="name"))


def get_deduction_map():
	"""{account: deduction type} from the Deduction Account Map in General Settings."""
	rows = frappe.get_all(
		"Incentive Deduction Map",
		filters={"parent": "General Settings", "parenttype": "General Settings"},
		fields=["account", "deduction_type"],
	)
	return {r.account: r.deduction_type for r in rows}
