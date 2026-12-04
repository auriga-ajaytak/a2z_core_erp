"""Book an approved payout batch: Purchase Invoice for external referrers, Additional Salary for
employees, and follow the vouchers back to the ledger (UC-E01..E10)."""

import frappe
from frappe import _
from frappe.query_builder import DocType
from frappe.utils import add_months, flt, get_first_day, get_last_day, getdate, today

from a2z_core_erp.a2z_core_erp.utils import calculate_tax_category

LEDGER, BATCH = "Incentive Ledger", "Incentive Payout Batch"
CLAWBACK = "Clawback Pending"
PI, AS = "Purchase Invoice", "Additional Salary"


# ---- pure rules ----


def build_invoice_rows(items):
	"""One Purchase Invoice row per Sales Invoice, plus the discount that nets clawbacks (UC-E01, D06).

	items: dicts with sales_invoice, amount, action, clawback (bool) for one member of the batch.
	An invoice whose included amounts add up to zero or less gets no row; its shortfall joins the discount.
	"""
	per_invoice, discount = {}, 0.0
	for r in items:
		if r.get("action", "Include") != "Include":
			continue
		if r.get("clawback"):
			discount += abs(flt(r["amount"]))
		else:
			per_invoice[r["sales_invoice"]] = per_invoice.get(r["sales_invoice"], 0.0) + flt(r["amount"])
	rows = []
	for invoice, amount in per_invoice.items():
		if flt(amount, 2) > 0:
			rows.append((invoice, flt(amount, 2)))
		else:
			discount += abs(flt(amount))
	return rows, flt(discount, 2)


def payroll_date(payout_month, rule):
	"""Date put on the employee's Additional Salary (UC-E06)."""
	month = get_first_day(getdate(payout_month))
	return get_last_day(month) if rule == "Last Day of Payout Month" else add_months(month, 1)


def open_payroll_date(date, slips):
	"""First date at or after `date` that no submitted Salary Slip covers.

	slips: (start_date, end_date) pairs of the employee's submitted slips. A date inside a slip's
	period moves to the first day of the month after that period, and is checked again.
	"""
	date = getdate(date)
	for _i in range(len(slips) + 1):
		covering = [end for start, end in slips if getdate(start) <= date <= getdate(end)]
		if not covering:
			return date
		date = get_first_day(add_months(max(getdate(e) for e in covering), 1))
	return date


def _submitted_slip_periods(employee, from_date):
	rows = frappe.get_all("Salary Slip", filters={"employee": employee, "docstatus": 1, "end_date": (">=", from_date)}, fields=["start_date", "end_date"])
	return [(r.start_date, r.end_date) for r in rows]


# ---- creating vouchers ----


def _key(member_type, employee, supplier):
	return (member_type, employee or supplier)


@frappe.whitelist()
def create_vouchers(name: str):
	"""Create the booking vouchers of an approved batch (UC-E01, E06). Safe to press again: a member
	that already has a voucher is skipped."""
	if "Incentive Finance" not in frappe.get_roles():
		frappe.throw(_("Only Incentive Finance can create vouchers."), frappe.PermissionError)
	batch = frappe.get_doc(BATCH, name)
	if batch.docstatus != 1 or batch.status not in ("Approved", "Booked"):
		frappe.throw(_("Vouchers can only be created from an Approved batch."))
	settings = frappe.get_doc("General Settings")
	items_by_member = {}
	for i in batch.items:
		items_by_member.setdefault(_key(i.member_type, i.employee, i.supplier), []).append(i)
	created, failed, moved = [], [], []
	for member in batch.member_summary:
		if (flt(member.net_payable) <= 0 and flt(member.recovery_amount) <= 0) or member.booking_voucher:
			continue
		items = items_by_member.get(_key(member.member_type, member.employee, member.supplier), [])
		frappe.db.savepoint("incentive_booking")
		try:
			voucher = (
				_purchase_invoice(batch, member, items, settings)
				if member.member_type == "External"
				else _additional_salary(batch, member, settings)
			)
			_link(batch, member, items, voucher)
			created.append(voucher.name)
			if voucher.flags.get("moved_from"):
				moved.append(_("{0}: {1} moved from {2} to {3}, because the salary slip of that month is already submitted.").format(member.member_name, voucher.name, voucher.flags.moved_from, voucher.payroll_date))
		except Exception as e:
			frappe.db.rollback(save_point="incentive_booking")
			failed.append(f"{member.member_name}: {frappe.as_unicode(e)}")
	refresh_batch_status(name)
	return {"created": created, "failed": failed, "moved": moved}


def _purchase_invoice(batch, member, items, settings):
	for field, label in (("si_commission_expense_account", _("Commission Expense Account")), ("si_service_item", _("Service Item for Purchase Invoice"))):
		if not settings.get(field):
			frappe.throw(_("Set {0} in General Settings > Sales Incentive Parameters.").format(label))
	rows, discount = build_invoice_rows(
		[{"sales_invoice": i.sales_invoice, "amount": i.amount, "action": i.action, "clawback": i.ledger_status == CLAWBACK} for i in items]
	)
	if not rows:
		frappe.throw(_("Nothing to book for this member."))
	customers = dict(
		frappe.get_all("Sales Invoice", filters={"name": ("in", [r[0] for r in rows])}, fields=["name", "customer"], as_list=True)
	)
	groups = dict(frappe.get_all("Customer", filters={"name": ("in", list(set(customers.values())))}, fields=["name", "customer_group"], as_list=True))
	supplier_address, billing_address, tax_category = _addresses(member.supplier, batch.company)
	supplier_category = frappe.db.get_value("Supplier", member.supplier, "tax_withholding_category")
	cost_center = frappe.get_cached_value("Company", batch.company, "cost_center")
	first_customer = customers[rows[0][0]]
	pi = frappe.new_doc(PI)
	pi.update(
		{
			"supplier": member.supplier, "company": batch.company, "posting_date": today(), "bill_no": batch.name, "bill_date": today(),
			"cost_center": cost_center, "customer_project": first_customer, "client_group": groups.get(first_customer),
			"supplier_address": supplier_address, "billing_address": billing_address, "shipping_address": billing_address,
			"tax_category": tax_category, "incentive_booking": 1, "incentive_payout_batch": batch.name,
			"remarks": _("Sales incentive payout {0}").format(batch.name),
			"apply_tds": 1 if supplier_category else 0, "tax_withholding_category": supplier_category,
			"discount_amount": discount, "apply_discount_on": "Net Total",
		}
	)
	for invoice, amount in rows:
		customer = customers[invoice]
		pi.append("items", {
			"item_code": settings.si_service_item, "qty": 1, "rate": amount, "expense_account": settings.si_commission_expense_account,
			"cost_center": cost_center, "customer_project": customer, "client_group": groups.get(customer),
			"incentive_sales_invoice": invoice, "description": _("Sales incentive on {0} ({1})").format(invoice, customer),
		})
	pi.insert(ignore_permissions=True)
	return pi


def _first_address(link_doctype, link_name):
	names = frappe.get_all("Dynamic Link", filters={"link_doctype": link_doctype, "link_name": link_name, "parenttype": "Address"}, pluck="parent")
	if not names:
		return None
	return frappe.get_all("Address", filters={"name": ("in", names), "disabled": 0}, pluck="name", order_by="is_primary_address desc, creation asc", limit=1)[:1] or None


def _addresses(supplier, company):
	"""Supplier address, company billing address and the GST tax category between them.

	The invoice is a draft, so Finance can still change the company address before submitting.
	"""
	supplier_address = _first_address("Supplier", supplier)
	if not supplier_address:
		frappe.throw(_("Supplier {0} has no address. Add an address with its GST State, then create the voucher again.").format(supplier))
	billing = _first_address("Company", company)
	if not billing:
		frappe.throw(_("Company {0} has no address to use as the billing address.").format(company))
	category = calculate_tax_category(supplier_address[0], billing[0])
	if not category:
		frappe.throw(_("GST State is missing on the address of supplier {0} or on the company address {1}.").format(supplier, billing[0]))
	return supplier_address[0], billing[0], category


def _additional_salary(batch, member, settings):
	"""Earning for a positive net, Incentive Recovery deduction when clawbacks exceed earnings (UC-E06, F06)."""
	recovery = flt(member.net_payable) <= 0
	component = settings.si_recovery_salary_component if recovery else settings.si_incentive_salary_component
	if not component:
		frappe.throw(_("Set {0} in General Settings > Sales Incentive Parameters.").format(_("Incentive Recovery Salary Component") if recovery else _("Incentive Salary Component")))
	amount = flt(member.recovery_amount if recovery else member.net_payable, 2)
	remark = _("Recovery of sales incentive clawback, booked from Incentive Payout Batch {0}.") if recovery else _("Sales incentive for {0}, booked from Incentive Payout Batch {1}.")
	wanted = payroll_date(batch.payout_month, settings.si_additional_salary_date or "First Day of Next Month")
	date = open_payroll_date(wanted, _submitted_slip_periods(member.employee, wanted))
	if date != wanted:
		remark += " " + _("The salary slip for {0} was already submitted, so the date was moved to {1}.").format(wanted, date)
	doc = frappe.new_doc(AS)
	doc.update(
		{
			"employee": member.employee, "company": batch.company, "salary_component": component,
			"amount": amount, "currency": frappe.get_cached_value("Company", batch.company, "default_currency"),
			"payroll_date": date,
			"overwrite_salary_structure_amount": 0, "ref_doctype": BATCH, "ref_docname": batch.name,
			"custom_remarks": remark.format(*(([batch.name]) if recovery else [frappe.format(batch.payout_month, {"fieldtype": "Data"}), batch.name])),
		}
	)
	doc.insert(ignore_permissions=True)
	_link(batch, member, [i for i in batch.items if _key(i.member_type, i.employee, i.supplier) == _key(member.member_type, member.employee, member.supplier)], doc)
	doc.submit()  # the existing a2z hook then refreshes the employee's draft Salary Slip
	if date != wanted:
		doc.flags.moved_from = wanted
	return doc


def _link(batch, member, items, voucher):
	"""Remember which voucher booked a member, on the batch and on each ledger row."""
	frappe.db.set_value("Incentive Payout Member Summary", member.name, {"booking_voucher_type": voucher.doctype, "booking_voucher": voucher.name}, update_modified=False)
	names = [i.ledger_row for i in items if i.ledger_row and i.action == "Include"]
	if names:
		frappe.db.set_value(LEDGER, {"name": ("in", names)}, {"booking_voucher_type": voucher.doctype, "booking_voucher": voucher.name})


# ---- following the vouchers (hooks) ----


def _set_status(voucher_name, from_statuses, status):
	if from_statuses:
		frappe.db.set_value(LEDGER, {"booking_voucher": voucher_name, "status": ("in", from_statuses)}, "status", status)


def _unlink(voucher_type, voucher_name, batch, restore_from):
	"""A cancelled or deleted voucher frees its members so they can be booked again."""
	_set_status(voucher_name, restore_from, "Approved")
	frappe.db.set_value(LEDGER, {"booking_voucher": voucher_name}, {"booking_voucher_type": None, "booking_voucher": None})
	frappe.db.set_value("Incentive Payout Member Summary", {"parent": batch, "booking_voucher": voucher_name}, {"booking_voucher_type": None, "booking_voucher": None}, update_modified=False)
	refresh_batch_status(batch)


def on_purchase_invoice_submit(doc, method=None):
	if doc.get("incentive_booking") and doc.get("incentive_payout_batch"):
		_set_status(doc.name, ("Approved",), "Booked")
		refresh_batch_status(doc.incentive_payout_batch)


def on_purchase_invoice_cancel(doc, method=None):
	if doc.get("incentive_booking") and doc.get("incentive_payout_batch"):
		_unlink(PI, doc.name, doc.incentive_payout_batch, ("Booked", "Paid"))


def on_purchase_invoice_trash(doc, method=None):
	if doc.get("incentive_booking") and doc.get("incentive_payout_batch"):
		_unlink(PI, doc.name, doc.incentive_payout_batch, ("Approved",))


def on_payment_for_purchase_invoice(doc, method=None):
	"""A Payment Entry against an incentive Purchase Invoice makes its rows Paid, and Booked again if cancelled (UC-E05)."""
	names = [r.reference_name for r in doc.get("references") or [] if r.reference_doctype == PI]
	if not names:
		return
	for row in frappe.get_all(PI, filters={"name": ("in", names), "incentive_booking": 1}, fields=["name", "outstanding_amount", "docstatus", "incentive_payout_batch"]):
		paid = row.docstatus == 1 and flt(row.outstanding_amount) <= 0
		_set_status(row.name, ("Booked",) if paid else ("Paid",), "Paid" if paid else "Booked")
		refresh_batch_status(row.incentive_payout_batch)


def _incentive_batch(doc):
	"""The payout batch an Additional Salary was raised from, if it is an incentive one."""
	return doc.ref_docname if doc.get("ref_doctype") == BATCH else None


def on_additional_salary_submit(doc, method=None):
	if _incentive_batch(doc):
		_set_status(doc.name, ("Approved",), "Booked")
		refresh_batch_status(doc.ref_docname)


def on_additional_salary_cancel(doc, method=None):
	if _incentive_batch(doc):
		_unlink(AS, doc.name, doc.ref_docname, ("Booked", "Paid"))


def on_salary_slip(doc, method=None):
	"""Submitting the Salary Slip that carries an incentive Additional Salary makes its rows Paid (UC-E06)."""
	names = [d.additional_salary for d in (doc.get("earnings") or []) + (doc.get("deductions") or []) if d.get("additional_salary")]
	if not names:
		return
	incentive = frappe.get_all(AS, filters={"name": ("in", names), "ref_doctype": BATCH}, fields=["name", "ref_docname"])
	submitted = doc.docstatus == 1
	for row in incentive:
		_set_status(row.name, ("Booked",) if submitted else ("Paid",), "Paid" if submitted else "Booked")
		refresh_batch_status(row.ref_docname)


def refresh_batch_status(batch_name):
	"""Booked once every member has a voucher; Closed once every included row is Paid."""
	if not batch_name or not frappe.db.exists(BATCH, batch_name):
		return
	status, docstatus = frappe.db.get_value(BATCH, batch_name, ["status", "docstatus"])
	if docstatus != 1 or status not in ("Approved", "Booked", "Closed"):
		return
	members = frappe.get_all(
		"Incentive Payout Member Summary", filters={"parent": batch_name}, or_filters=[["net_payable", ">", 0], ["recovery_amount", ">", 0]], fields=["booking_voucher"]
	)
	if not members or not all(m.booking_voucher for m in members):
		new = "Approved"
	else:
		open_rows = frappe.db.count(LEDGER, {"payout_batch": batch_name, "status": ("in", ("Approved", "Booked"))})
		new = "Booked" if open_rows else "Closed"
	if new != status:
		frappe.db.set_value(BATCH, batch_name, "status", new, update_modified=False)
