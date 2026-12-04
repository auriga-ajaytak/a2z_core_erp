import unittest

import frappe
from frappe.model.workflow import apply_workflow
from frappe.tests.utils import FrappeTestCase

from a2z_core_erp.a2z_core_erp.sales_incentive import booking, employee_exit, payout, reversal
from a2z_core_erp.a2z_core_erp.sales_incentive.payout import get_earnings

SUPPLIER, EMPLOYEE, COMPANY = "SUP-2026-00774", "A-00004", "A2Z Infraservices Limited"


class TestPureReversal(unittest.TestCase):
	def rows(self, *pairs):
		return [{"status": s, "amount": a} for s, a in pairs]

	def test_f04_paid_incentive_blocks_cancel(self):
		self.assertEqual(reversal.unrecovered_paid(self.rows(("Paid", 100))), 100)

	def test_f04_clawback_raised_releases_the_block(self):
		self.assertEqual(reversal.unrecovered_paid(self.rows(("Paid", 100), ("Clawback Pending", -100))), 0)
		self.assertEqual(reversal.unrecovered_paid(self.rows(("Paid", 100), ("Recovered", -100))), 0)

	def test_f04_unpaid_rows_do_not_block(self):
		self.assertEqual(reversal.unrecovered_paid(self.rows(("Earned", 100), ("Booked", 50), ("Reversed", 0))), 0)

	def test_f06_employee_shortfall_stays_in_batch_referrer_is_deferred(self):
		earn = [{"member_type": "Internal", "employee": "E1", "amount": 100}, {"member_type": "External", "supplier": "S1", "amount": 100}]
		claw = [{"member_type": "Internal", "employee": "E1", "amount": -300}, {"member_type": "External", "supplier": "S1", "amount": -300}]
		e, c, deferred = payout.defer_negative_members(earn, claw)
		self.assertEqual(deferred, {("External", "S1")})
		self.assertEqual([r["member_type"] for r in e + c], ["Internal", "Internal"])

	def test_f06_summary_reports_the_shortfall(self):
		rows = [{"member_type": "Internal", "employee": "E1", "member_name": "E", "amount": 100, "action": "Include", "clawback": False},
			{"member_type": "Internal", "employee": "E1", "member_name": "E", "amount": -300, "action": "Include", "clawback": True}]
		m = payout.summarise(rows)["members"][0]
		self.assertEqual((m["net_payable"], m["short"]), (0, 200))


class TestReversalFlow(FrappeTestCase):
	def setUp(self):
		self.invoice = frappe.db.get_value("Sales Invoice", {"company": COMPANY, "docstatus": 1, "is_return": 0, "incentive_policy": ("is", "set"), "name": ("like", "A2ZHR%")}, "name")
		if not (self.invoice and frappe.db.exists("Supplier", SUPPLIER) and frappe.db.exists("Employee", EMPLOYEE)):
			self.skipTest("Sample invoice, referrer or employee not on this site")
		gs = frappe.get_doc("General Settings")
		if not (gs.si_commission_expense_account and gs.si_service_item and gs.si_incentive_salary_component and gs.si_recovery_salary_component):
			self.skipTest("Booking settings are not filled")
		frappe.db.set_value("Incentive Ledger", {"company": COMPANY, "status": ("in", ("Earned", "Held", "Clawback Pending")), "payout_batch": ("is", "not set")}, "status", "Excluded")
		frappe.db.set_value("Incentive Ledger", {"sales_invoice": self.invoice}, "status", "Excluded")  # sample rows must not count
		TestAddress().ensure()

	def tearDown(self):
		frappe.db.rollback()

	def ledger(self, **kw):
		d = {"doctype": "Incentive Ledger", "company": COMPANY, "sales_invoice": self.invoice, "realisation_date": "2026-12-01", "status": "Earned"}
		d.update(kw)
		return frappe.get_doc(d).insert(ignore_permissions=True, ignore_links=True)

	def employee_row(self, amount, **kw):
		return self.ledger(member_type="Internal", employee=EMPLOYEE, member_name="Employee", amount=amount, **kw)

	def referrer_row(self, amount, **kw):
		return self.ledger(member_type="External", supplier=SUPPLIER, member_name="Referrer", amount=amount, **kw)

	def approved_batch(self, month="2031-06-01"):
		b = frappe.get_doc({"doctype": "Incentive Payout Batch", "company": COMPANY, "payout_month": month}).insert()
		get_earnings(b.name)
		b = apply_workflow(frappe.get_doc("Incentive Payout Batch", b.name), "Certify")
		return apply_workflow(frappe.get_doc("Incentive Payout Batch", b.name), "Approve")

	def test_f04_cancel_blocked_when_paid(self):
		self.employee_row(500, status="Paid")
		with self.assertRaises(frappe.ValidationError):
			reversal.block_cancel_if_paid(frappe.get_doc("Sales Invoice", self.invoice))

	def test_f04_cancel_allowed_after_clawback_or_when_only_booked(self):
		self.employee_row(500, status="Paid")
		self.employee_row(-500, status="Clawback Pending")
		self.employee_row(300, status="Booked")
		reversal.block_cancel_if_paid(frappe.get_doc("Sales Invoice", self.invoice))

	def test_f06_employee_shortfall_books_incentive_recovery_deduction(self):
		self.employee_row(5000)
		self.employee_row(-8000, status="Clawback Pending", reason="test")
		b = self.approved_batch()
		summary = next(m for m in b.member_summary if m.employee == EMPLOYEE)
		self.assertEqual((summary.net_payable, summary.recovery_amount), (0, 3000))
		result = booking.create_vouchers(b.name)
		self.assertEqual(result["failed"], [])
		doc = frappe.get_doc("Additional Salary", frappe.db.get_value("Incentive Payout Member Summary", summary.name, "booking_voucher"))
		self.assertEqual((doc.docstatus, doc.amount, doc.salary_component), (1, 3000, frappe.db.get_single_value("General Settings", "si_recovery_salary_component")))
		self.assertIn("Recovery", doc.custom_remarks)
		self.assertEqual(frappe.db.get_value("Incentive Payout Batch", b.name, "status"), "Booked")

	def test_f06_batch_with_only_an_employee_clawback_can_be_approved(self):
		self.employee_row(-2000, status="Clawback Pending", reason="test")
		b = self.approved_batch()
		self.assertEqual(b.docstatus, 1)
		self.assertEqual(next(m.recovery_amount for m in b.member_summary if m.employee == EMPLOYEE), 2000)

	def test_f07_exited_employee_clawback_is_flagged_and_kept_out_of_batches(self):
		row = self.employee_row(-700, status="Clawback Pending", reason="test")
		employee_exit.flag_full_and_final(EMPLOYEE)
		self.assertEqual(frappe.db.get_value("Incentive Ledger", row.name, "for_full_and_final"), 1)
		b = frappe.get_doc({"doctype": "Incentive Payout Batch", "company": COMPANY, "payout_month": "2031-06-01"}).insert()
		self.employee_row(100)
		get_earnings(b.name)
		self.assertNotIn(row.name, [i.ledger_row for i in frappe.get_doc("Incentive Payout Batch", b.name).items])

	def test_f05_debit_note_for_referrer_clawbacks_and_release_on_cancel(self):
		rows = [self.referrer_row(-400, status="Clawback Pending", reason="test"), self.referrer_row(-100, status="Clawback Pending", reason="test")]
		name = reversal.raise_debit_note(SUPPLIER, COMPANY)
		note = frappe.get_doc("Purchase Invoice", name)
		self.assertEqual((note.docstatus, note.is_return, note.grand_total), (0, 1, -500))
		self.assertEqual({frappe.db.get_value("Incentive Ledger", r.name, "status") for r in rows}, {"Recovered"})
		reversal.on_debit_note_cancel(note)
		self.assertEqual({frappe.db.get_value("Incentive Ledger", r.name, "status") for r in rows}, {"Clawback Pending"})

	def test_f05_debit_note_needs_a_pending_clawback(self):
		with self.assertRaises(frappe.ValidationError):
			reversal.raise_debit_note(SUPPLIER, COMPANY)


class TestAddress:
	def ensure(self):
		if frappe.db.get_all("Dynamic Link", filters={"link_doctype": "Supplier", "link_name": SUPPLIER, "parenttype": "Address"}):
			return
		ref = frappe.db.get_value("Address", {"gst_state": ("is", "set"), "custom_custom_state": ("is", "set"), "custom_custom_city": ("is", "set")},
			["gst_state", "state", "custom_custom_state", "custom_custom_city", "city", "pincode"], as_dict=True)
		frappe.get_doc({"doctype": "Address", "address_title": "Test Referrer", "address_type": "Billing", "address_line1": "1 Test Road", "city": ref.city or "City",
			"state": ref.state, "gst_state": ref.gst_state, "custom_custom_state": ref.custom_custom_state, "custom_custom_city": ref.custom_custom_city, "pincode": ref.pincode,
			"country": "India", "gst_category": "Unregistered", "links": [{"link_doctype": "Supplier", "link_name": SUPPLIER}]}).insert(ignore_permissions=True)
