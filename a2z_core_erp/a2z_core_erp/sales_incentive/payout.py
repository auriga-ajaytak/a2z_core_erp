"""Monthly payout batch: pick earnings, certify, approve (UC-D01..D06)."""

import calendar

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.utils import add_to_date, flt, get_first_day, get_last_day, getdate, now_datetime

from a2z_core_erp.a2z_core_erp.sales_incentive.realisation import check_pending_realisations

OPEN_STATUSES = ("Draft", "Certified", "Approved")
LEDGER = "Incentive Ledger"
CLAWBACK = "Clawback Pending"


# ---- pure rules ----


def month_start(date):
	return get_first_day(getdate(date))


def compute_cutoff(month_date, rule, day=None):
	"""Cut-off date of a payout month (UC-D01): month-end, or a fixed day of that month."""
	if rule == "Fixed Day of Month" and day:
		last = calendar.monthrange(getdate(month_date).year, getdate(month_date).month)[1]
		return getdate(month_date).replace(day=min(int(day), last))
	return get_last_day(getdate(month_date))


def summarise(rows):
	"""Totals and per-member summary of a batch (UC-D06).

	rows: dicts with member_type, employee, supplier, member_name, amount, action, clawback (bool).
	Included earnings are netted against the member's clawbacks; a negative net books nothing.
	"""
	members = {}
	for r in rows:
		key = (r["member_type"], r.get("employee") or r.get("supplier"))
		m = members.setdefault(key, {"member_type": r["member_type"], "employee": r.get("employee"), "supplier": r.get("supplier"),
			"member_name": r.get("member_name"), "earned": 0.0, "clawback": 0.0})
		if r.get("clawback"):
			m["clawback"] += abs(flt(r["amount"]))
		elif r.get("action", "Include") == "Include":
			m["earned"] += flt(r["amount"])
	out = []
	for m in members.values():
		earned, claw = flt(m["earned"], 2), flt(m["clawback"], 2)
		net = flt(earned - claw, 2)
		out.append({**{k: m[k] for k in ("member_type", "employee", "supplier", "member_name")}, "earned": earned,
			"clawback_netted": flt(min(claw, max(earned, 0)), 2), "net_payable": max(net, 0), "short": flt(max(-net, 0), 2)})
	return {
		"members": out,
		"total_earned": flt(sum(m["earned"] for m in out), 2),
		"total_clawback": flt(sum(m["clawback_netted"] for m in out), 2),
		"net_payable": flt(sum(m["net_payable"] for m in out), 2),
	}


def defer_negative_members(earnings, clawbacks):
	"""Referrers whose recoveries exceed their earnings stay out of the batch and carry on.

	Employees stay in: the shortfall is recovered through the Incentive Recovery deduction (UC-F06).
	"""
	totals = {}
	for r in earnings + clawbacks:
		if r["member_type"] != "External":
			continue
		key = (r["member_type"], r.get("employee") or r.get("supplier"))
		totals[key] = totals.get(key, 0) + flt(r["amount"])
	deferred = {k for k, v in totals.items() if v < 0}
	keep = lambda rows: [r for r in rows if r["member_type"] != "External" or (r["member_type"], r.get("supplier")) not in deferred]
	return keep(earnings), keep(clawbacks), deferred


# ---- document rules ----


def _row(item):
	return {"member_type": item.member_type, "employee": item.employee, "supplier": item.supplier, "member_name": item.member_name,
		"amount": item.amount, "action": item.action, "clawback": item.ledger_status == CLAWBACK}


def validate_batch(doc):
	before = doc.get_doc_before_save()
	doc.payout_month = month_start(doc.payout_month)
	doc.cut_off_date = _cutoff(doc.payout_month)
	_check_one_open_batch(doc)
	_check_items(doc, before)
	_apply_summary(doc)
	_check_state_change(doc, before)


def _cutoff(month_date):
	settings = frappe.get_cached_doc("General Settings")
	return compute_cutoff(month_date, settings.si_cutoff_rule or "Calendar Month-end", settings.si_cutoff_day)


def _check_one_open_batch(doc):
	other = frappe.db.get_value(
		"Incentive Payout Batch",
		{"company": doc.company, "payout_month": doc.payout_month, "status": ("in", OPEN_STATUSES), "name": ("!=", doc.name or "")},
	)
	if other:
		frappe.throw(_("Batch {0} is already open for {1} in this month.").format(other, doc.company))


def _check_items(doc, before):
	for item in doc.get("items") or []:
		if item.ledger_status == CLAWBACK:
			item.action = "Include"
		if item.action in ("Hold", "Exclude") and not (item.reason or "").strip():
			frappe.throw(_("Row {0}: a reason is compulsory to {1} an incentive.").format(item.idx, item.action))
	if not before:
		return
	old = {i.ledger_row: i for i in before.get("items") or []}
	if before.status != "Draft":
		_check_locked(doc, before, old)
	approver = "Incentive Approver" in frappe.get_roles()
	for item in doc.get("items") or []:
		prior = old.get(item.ledger_row)
		if prior and item.action != prior.action and item.action != "Include" and not approver:
			frappe.throw(_("Only the Incentive Approver can Hold or Exclude a row."))


def _check_locked(doc, before, old):
	"""After Finance certifies, rows cannot change; the approver may only Hold or Exclude (UC-D02)."""
	if before.status == "Certified":
		same = {i.ledger_row: round(flt(i.amount), 2) for i in doc.get("items") or []}
		if same != {k: round(flt(v.amount), 2) for k, v in old.items()}:
			frappe.throw(_("The rows of a certified batch cannot be changed."))
		return
	for item in doc.get("items") or []:
		prior = old.get(item.ledger_row)
		if not prior or prior.action != item.action or (prior.reason or "") != (item.reason or ""):
			frappe.throw(_("Rows of a {0} batch cannot be changed.").format(before.status))
	if len(doc.get("items") or []) != len(old):
		frappe.throw(_("Rows of a {0} batch cannot be changed.").format(before.status))


def _apply_summary(doc):
	result = summarise([_row(i) for i in doc.get("items") or []])
	doc.set("member_summary", [
		{k: m[k] for k in ("member_type", "employee", "supplier", "member_name", "earned", "clawback_netted", "net_payable")}
		| {"recovery_amount": m["short"] if m["member_type"] == "Internal" else 0}
		for m in result["members"]
	])
	doc.total_earned, doc.total_clawback, doc.net_payable = result["total_earned"], result["total_clawback"], result["net_payable"]
	doc._short_members = [m["member_name"] for m in result["members"] if m["short"] and m["member_type"] == "External"]


def _check_state_change(doc, before):
	prior = before.status if before else "Draft"
	if doc.status == prior:
		return
	if doc.status in ("Certified", "Approved"):
		has_earning = any(i.action == "Include" and i.ledger_status != CLAWBACK for i in doc.get("items") or [])
		has_recovery = any(flt(m.recovery_amount) > 0 for m in doc.get("member_summary") or [])  # employee clawback only (UC-F06)
		if not (has_earning or has_recovery):
			frappe.throw(_("Include at least one earning row before {0}.").format(doc.status.lower()))
		if doc._short_members:
			frappe.throw(_("Recoveries are higher than earnings for {0}. Remove their rows from the batch or include their held earnings.").format(", ".join(doc._short_members)))
	if doc.status == "Certified":
		doc.certified_by, doc.certified_on = frappe.session.user, now_datetime()
	elif doc.status == "Approved":
		doc.approved_by, doc.approved_on = frappe.session.user, now_datetime()
	elif doc.status == "Draft":
		doc.certified_by = doc.certified_on = doc.approved_by = doc.approved_on = None


# ---- ledger side effects ----


def _names(rows):
	return [r.ledger_row for r in rows if r.ledger_row]


def sync_after_save(doc):
	_hold_rows(doc)


def finalise_approval(doc):
	"""Submitting the batch is the approval (UC-D03)."""
	_finalise(doc)


def restore_rows(doc):
	"""Cancelling an approved batch (before booking) frees its rows again."""
	if doc.status in ("Booked", "Closed") or frappe.db.get_value("Incentive Payout Batch", doc.name, "status") in ("Booked", "Closed"):
		frappe.throw(_("A batch with booked vouchers cannot be cancelled. Cancel the vouchers first."))
	ledger = DocType(LEDGER)
	for item in doc.get("items") or []:
		if not item.ledger_row:
			continue
		restored = item.ledger_status if item.ledger_status in ("Earned", "Held", CLAWBACK) else "Earned"
		frappe.db.set_value(LEDGER, {"name": item.ledger_row, "status": ("in", ("Approved", "Recovered", "Excluded", "In Batch"))}, "status", restored)
	names = _names(doc.get("items") or [])
	if names:
		frappe.qb.update(ledger).set(ledger.payout_batch, None).where(ledger.name.isin(names)).run()
	doc.db_set("status", "Cancelled")


def _hold_rows(doc):
	"""Rows picked into a draft or certified batch show In Batch; rows taken out go back (UC-D01)."""
	if doc.status not in ("Draft", "Certified"):
		return
	ledger = DocType(LEDGER)
	picked = _names(doc.get("items") or [])
	assigned = frappe.get_all(LEDGER, filters={"payout_batch": doc.name}, fields=["name", "status"])
	removed = [r.name for r in assigned if r.name not in set(picked)]
	if removed:
		frappe.qb.update(ledger).set(ledger.payout_batch, None).where(ledger.name.isin(removed)).run()
		frappe.db.set_value(LEDGER, {"name": ("in", removed), "status": "In Batch"}, "status", "Earned")
	if picked:
		frappe.qb.update(ledger).set(ledger.payout_batch, doc.name).where(ledger.name.isin(picked)).run()
		frappe.db.set_value(LEDGER, {"name": ("in", picked), "status": "Earned"}, "status", "In Batch")


def _finalise(doc):
	"""On approval: included earnings become Approved, recoveries Recovered, Hold carries on, Exclude never pays."""
	items = doc.get("items") or []
	by = lambda pred: [i.ledger_row for i in items if pred(i)]
	groups = {
		"Approved": by(lambda i: i.action == "Include" and i.ledger_status != CLAWBACK),
		"Recovered": by(lambda i: i.ledger_status == CLAWBACK),
		"Held": by(lambda i: i.action == "Hold"),
		"Excluded": by(lambda i: i.action == "Exclude"),
	}
	for status, names in groups.items():
		if names:
			frappe.db.set_value(LEDGER, {"name": ("in", names)}, "status", status)
	if groups["Held"]:
		ledger = DocType(LEDGER)
		frappe.qb.update(ledger).set(ledger.payout_batch, None).where(ledger.name.isin(groups["Held"])).run()


def release_rows(doc):
	"""Deleting a draft batch frees its rows."""
	if doc.status not in ("Draft", "Cancelled"):
		frappe.throw(_("Only a Draft or Cancelled batch can be deleted."))
	doc.items = []
	_hold_rows(doc)


# ---- get earnings ----


@frappe.whitelist()
def get_earnings(name: str):
	"""Fill a Draft batch with the earned, unbooked rows up to the cut-off date (UC-D01, D04, D06)."""
	if "Incentive Finance" not in frappe.get_roles():
		frappe.throw(_("Only Incentive Finance can get earnings."), frappe.PermissionError)
	doc = frappe.get_doc("Incentive Payout Batch", name)
	if doc.status != "Draft":
		frappe.throw(_("Earnings can only be fetched while the batch is Draft."))
	check_pending_realisations()  # receipts cleared today must not be missed
	earnings, clawbacks = _candidates(doc)
	earnings, clawbacks, deferred = defer_negative_members(earnings, clawbacks)
	doc.set("items", [_item(r) for r in earnings + clawbacks])
	doc.deferred_note = ", ".join(sorted(str(k[1]) for k in deferred)) or None
	doc.save()
	return {"rows": len(doc.items), "deferred": len(deferred)}


def _candidates(doc):
	base = {"company": doc.company, "payout_batch": ("is", "not set")}
	fields = ["name", "sales_invoice", "realisation_entry", "realisation_date", "member_type", "employee", "supplier", "member_name", "amount", "status"]
	earnings = frappe.get_all(LEDGER, filters={**base, "status": ("in", ("Earned", "Held")), "realisation_date": ("<=", doc.cut_off_date), "amount": ("!=", 0)}, fields=fields, order_by="realisation_date, creation")
	clawbacks = frappe.get_all(LEDGER, filters={**base, "status": CLAWBACK, "for_full_and_final": 0}, fields=fields, order_by="creation")
	entries = {r.realisation_entry for r in earnings + clawbacks if r.realisation_entry}
	settled = {e.name: e.amount_settled for e in frappe.get_all("Incentive Realisation Entry", filters={"name": ("in", list(entries))}, fields=["name", "amount_settled"])} if entries else {}
	lost = {}
	if entries:
		for d in frappe.get_all("Incentive Realisation Deduction", filters={"parent": ("in", list(entries))}, fields=["parent", "amount_lost"]):
			lost[d.parent] = lost.get(d.parent, 0) + flt(d.amount_lost)
	for r in earnings + clawbacks:
		r["amount_settled"], r["amount_lost"] = settled.get(r.realisation_entry, 0), lost.get(r.realisation_entry, 0)
	return earnings, clawbacks


def _item(r):
	return {
		"ledger_row": r["name"], "sales_invoice": r["sales_invoice"], "realisation_entry": r["realisation_entry"],
		"realisation_date": r["realisation_date"], "member_type": r["member_type"], "employee": r["employee"], "supplier": r["supplier"],
		"member_name": r["member_name"], "amount_settled": r["amount_settled"], "amount_lost": r["amount_lost"], "amount": r["amount"],
		"ledger_status": r["status"], "action": "Hold" if r["status"] == "Held" else "Include",
		"reason": _("Held in an earlier batch. Change to Include to release.") if r["status"] == "Held" else None,
	}
