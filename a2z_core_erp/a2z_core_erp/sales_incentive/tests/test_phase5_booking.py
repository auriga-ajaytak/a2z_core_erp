import datetime
import unittest

import frappe
from frappe.model.workflow import apply_workflow
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt, today

from a2z_core_erp.a2z_core_erp.sales_incentive import booking
from a2z_core_erp.a2z_core_erp.sales_incentive.payout import get_earnings

SUPPLIER, EMPLOYEE, COMPANY = "SUP-2026-00774", "A-00004", "A2Z Infraservices Limited"


class TestPureBooking(unittest.TestCase):
	def row(self, invoice, amount, action="Include", claw=False):
		return {"sales_invoice": invoice, "amount": amount, "action": action, "clawback": claw}

	def test_e01_one_row_per_sales_invoice(self):
		rows, discount = booking.build_invoice_rows([self.row("A", 500), self.row("A", 250), self.row("B", 100)])
		self.assertEqual((rows, discount), ([("A", 750.0), ("B", 100.0)], 0))

	def test_clawback_becomes_discount(self):
		rows, discount = booking.build_invoice_rows([self.row("A", 1000), self.row("X", -300, claw=True)])
		self.assertEqual((rows, discount), ([("A", 1000.0)], 300.0))

	def test_held_and_excluded_rows_are_not_booked(self):
		rows, _ = booking.build_invoice_rows([self.row("A", 1000), self.row("B", 500, "Hold"), self.row("C", 400, "Exclude")])
		self.assertEqual(rows, [("A", 1000.0)])

	def test_invoice_with_net_loss_has_no_row_and_adds_to_discount(self):
		rows, discount = booking.build_invoice_rows([self.row("A", 1000), self.row("B", 100), self.row("B", -150)])
		self.assertEqual((rows, discount), ([("A", 1000.0)], 50.0))

	def test_e06_date_in_a_submitted_slip_moves_to_the_next_open_month(self):
		d = datetime.date
		july = (d(2031, 7, 1), d(2031, 7, 31))
		aug = (d(2031, 8, 1), d(2031, 8, 31))
		self.assertEqual(booking.open_payroll_date(d(2031, 7, 1), []), d(2031, 7, 1))
		self.assertEqual(booking.open_payroll_date(d(2031, 7, 1), [july]), d(2031, 8, 1))
		self.assertEqual(booking.open_payroll_date(d(2031, 7, 31), [july, aug]), d(2031, 9, 1))  # August is submitted too
		self.assertEqual(booking.open_payroll_date(d(2031, 7, 1), [aug]), d(2031, 7, 1))  # a later slip does not matter

	def test_e06_payroll_date_rules(self):
		self.assertEqual(booking.payroll_date(datetime.date(2026, 12, 15), "First Day of Next Month"), datetime.date(2027, 1, 1))
		self.assertEqual(booking.payroll_date(datetime.date(2026, 12, 15), "Last Day of Payout Month"), datetime.date(2026, 12, 31))
		self.assertEqual(booking.payroll_date(datetime.date(2026, 2, 3), "First Day of Next Month"), datetime.date(2026, 3, 1))


class TestBookingFlow(FrappeTestCase):
	def setUp(self):
		self.invoice = frappe.db.get_value("Sales Invoice", {"company": COMPANY, "docstatus": 1, "is_return": 0, "name": ("like", "A2ZHR%")}, "name")
		if not (self.invoice and frappe.db.exists("Supplier", SUPPLIER) and frappe.db.exists("Employee", EMPLOYEE)):
			self.skipTest("Sample invoice, referrer or employee not on this site")
		gs = frappe.get_doc("General Settings")
		if not (gs.si_commission_expense_account and gs.si_service_item and gs.si_incentive_salary_component):
			self.skipTest("Booking settings are not filled")
		frappe.db.set_value("Supplier", SUPPLIER, "tax_withholding_category", "TDS - 194H - Individual")
		# earned rows users left in the ledger must not leak into these batches (rolled back)
		frappe.db.set_value("Incentive Ledger", {"company": COMPANY, "status": ("in", ("Earned", "Held", "Clawback Pending")), "payout_batch": ("is", "not set")}, "status", "Excluded")
		self.add_referrer_address()
		self.customer = frappe.db.get_value("Sales Invoice", self.invoice, "customer")

	def tearDown(self):
		frappe.db.rollback()

	def add_referrer_address(self):
		if frappe.db.get_all("Dynamic Link", filters={"link_doctype": "Supplier", "link_name": SUPPLIER, "parenttype": "Address"}):
			return
		ref = frappe.db.get_value("Address", {"gst_state": ("is", "set"), "custom_custom_state": ("is", "set"), "custom_custom_city": ("is", "set")},
			["gst_state", "state", "custom_custom_state", "custom_custom_city", "city", "pincode"], as_dict=True)
		frappe.get_doc({"doctype": "Address", "address_title": "Test Referrer", "address_type": "Billing", "address_line1": "1 Test Road", "city": ref.city or "City",
			"state": ref.state, "gst_state": ref.gst_state, "custom_custom_state": ref.custom_custom_state, "custom_custom_city": ref.custom_custom_city, "pincode": ref.pincode,
			"country": "India", "gst_category": "Unregistered", "links": [{"link_doctype": "Supplier", "link_name": SUPPLIER}]}).insert(ignore_permissions=True)

	def ledger(self, **kw):
		d = {"doctype": "Incentive Ledger", "company": COMPANY, "sales_invoice": self.invoice, "realisation_date": "2026-12-01", "status": "Earned"}
		d.update(kw)
		return frappe.get_doc(d).insert(ignore_permissions=True, ignore_links=True)

	def seed(self, supplier_amounts=(40000.0, 10000.0), employee_amount=20000.0, clawback=0):
		self.rows = []
		for a in supplier_amounts:
			self.rows.append(self.ledger(member_type="External", supplier=SUPPLIER, member_name="Referrer", amount=a))
		if employee_amount:
			self.rows.append(self.ledger(member_type="Internal", employee=EMPLOYEE, member_name="Employee", amount=employee_amount))
		if clawback:
			self.rows.append(self.ledger(member_type="External", supplier=SUPPLIER, member_name="Referrer", amount=-clawback, status="Clawback Pending", reason="test"))

	def approved_batch(self, month="2031-06-01"):
		b = frappe.get_doc({"doctype": "Incentive Payout Batch", "company": COMPANY, "payout_month": month}).insert()
		get_earnings(b.name)
		b = apply_workflow(frappe.get_doc("Incentive Payout Batch", b.name), "Certify")
		return apply_workflow(frappe.get_doc("Incentive Payout Batch", b.name), "Approve")

	def book(self, **seed):
		self.seed(**seed)
		b = self.approved_batch()
		result = booking.create_vouchers(b.name)
		return frappe.get_doc("Incentive Payout Batch", b.name), result

	def status_of(self, rows):
		return {frappe.db.get_value("Incentive Ledger", r.name, "status") for r in rows}

	def test_e01_e09_purchase_invoice_for_referrer(self):
		b, res = self.book()
		self.assertEqual(res["failed"], [])
		pi_name = next(n for n in res["created"] if frappe.db.exists("Purchase Invoice", n))
		pi = frappe.get_doc("Purchase Invoice", pi_name)
		self.assertEqual((pi.docstatus, pi.supplier, pi.incentive_booking, pi.incentive_payout_batch), (0, SUPPLIER, 1, b.name))
		self.assertEqual(len(pi.items), 1)  # one row per Sales Invoice
		row = pi.items[0]
		self.assertEqual((row.rate, row.incentive_sales_invoice, row.customer_project), (50000.0, self.invoice, self.customer))
		self.assertEqual(row.expense_account, frappe.db.get_single_value("General Settings", "si_commission_expense_account"))
		self.assertTrue(row.client_group)

	def test_e02_tds_194h_deducted(self):
		_, res = self.book()
		pi = frappe.get_doc("Purchase Invoice", next(n for n in res["created"] if frappe.db.exists("Purchase Invoice", n)))
		tds = [t for t in pi.taxes if t.account_head and "TDS" in t.account_head.upper() or t.get("is_tax_withholding_account")]
		self.assertTrue(tds, "TDS row expected")
		self.assertEqual(round(sum(abs(t.tax_amount) for t in tds), 2), 1000.0)  # 2% of 50,000

	def test_e03_below_threshold_no_tds(self):
		_, res = self.book(supplier_amounts=(5000.0,), employee_amount=0)
		pi = frappe.get_doc("Purchase Invoice", res["created"][0])
		self.assertEqual(len(pi.taxes), 0)

	def test_e06_additional_salary_moves_when_the_months_slip_is_submitted(self):
		datetime_date = datetime.date
		original = booking._submitted_slip_periods
		booking._submitted_slip_periods = lambda employee, from_date: [(datetime_date(2031, 7, 1), datetime_date(2031, 7, 31))]
		try:
			b, res = self.book()
		finally:
			booking._submitted_slip_periods = original
		self.assertEqual(res["failed"], [])
		self.assertEqual(len(res["moved"]), 1)
		member = next(m for m in b.member_summary if m.member_type == "Internal")
		doc = frappe.get_doc("Additional Salary", member.booking_voucher)
		self.assertEqual(str(doc.payroll_date), "2031-08-01")
		self.assertIn("moved", doc.custom_remarks)

	def test_e06_additional_salary_for_employee(self):
		b, res = self.book()
		member = next(m for m in b.member_summary if m.member_type == "Internal")
		self.assertEqual(member.booking_voucher_type, "Additional Salary")
		doc = frappe.get_doc("Additional Salary", member.booking_voucher)
		self.assertEqual((doc.docstatus, doc.employee, doc.amount, doc.ref_docname), (1, EMPLOYEE, 20000.0, b.name))
		self.assertEqual(doc.salary_component, frappe.db.get_single_value("General Settings", "si_incentive_salary_component"))
		self.assertEqual(str(doc.payroll_date), "2031-07-01")
		self.assertEqual(doc.ref_doctype, "Incentive Payout Batch")
		self.assertIn(b.name, doc.custom_remarks)
		self.assertEqual(frappe.db.get_value("Incentive Ledger", {"booking_voucher": doc.name}, "status"), "Booked")

	def test_clawback_netted_as_discount(self):
		_, res = self.book(clawback=10000)
		pi = frappe.get_doc("Purchase Invoice", next(n for n in res["created"] if frappe.db.exists("Purchase Invoice", n)))
		self.assertEqual(pi.discount_amount, 10000.0)
		self.assertEqual(round(pi.net_total, 2), 40000.0)

	def test_vouchers_are_not_created_twice(self):
		b, _ = self.book()
		again = booking.create_vouchers(b.name)
		self.assertEqual(again["created"], [])

	def test_pi_submit_books_payment_marks_paid_and_cancel_goes_back(self):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		b, res = self.book(employee_amount=0)
		pi = frappe.get_doc("Purchase Invoice", res["created"][0])
		rows = frappe.get_all("Incentive Ledger", filters={"booking_voucher": pi.name}, pluck="name")
		pi.submit()
		self.assertEqual({frappe.db.get_value("Incentive Ledger", r, "status") for r in rows}, {"Booked"})
		self.assertEqual(frappe.db.get_value("Incentive Payout Batch", b.name, "status"), "Booked")
		pe = get_payment_entry("Purchase Invoice", pi.name, bank_account="Bank Account - AIL")
		pe.reference_no, pe.reference_date = "T5-PAY", today()
		pe.company_address = pe.get("company_address") or frappe.db.get_value("Sales Invoice", self.invoice, "company_address")
		pe.insert()
		pe.submit()
		self.assertEqual({frappe.db.get_value("Incentive Ledger", r, "status") for r in rows}, {"Paid"})
		self.assertEqual(frappe.db.get_value("Incentive Payout Batch", b.name, "status"), "Closed")
		pe.cancel()
		self.assertEqual({frappe.db.get_value("Incentive Ledger", r, "status") for r in rows}, {"Booked"})
		self.assertEqual(frappe.db.get_value("Incentive Payout Batch", b.name, "status"), "Booked")

	def test_cancelled_pi_returns_rows_and_allows_booking_again(self):
		b, res = self.book(employee_amount=0)
		pi = frappe.get_doc("Purchase Invoice", res["created"][0])
		rows = frappe.get_all("Incentive Ledger", filters={"booking_voucher": pi.name}, pluck="name")
		pi.submit()
		pi.cancel()
		self.assertEqual({frappe.db.get_value("Incentive Ledger", r, "status") for r in rows}, {"Approved"})
		self.assertEqual(frappe.db.get_value("Incentive Payout Batch", b.name, "status"), "Approved")
		self.assertEqual(frappe.db.get_value("Incentive Payout Member Summary", {"parent": b.name, "member_type": "External"}, "booking_voucher"), None)
		again = booking.create_vouchers(b.name)
		self.assertEqual(len(again["created"]), 1)

	def test_deleting_draft_pi_frees_the_member(self):
		b, res = self.book(employee_amount=0)
		frappe.delete_doc("Purchase Invoice", res["created"][0], force=1)
		self.assertEqual(frappe.db.get_value("Incentive Payout Member Summary", {"parent": b.name}, "booking_voucher"), None)
		self.assertEqual(len(booking.create_vouchers(b.name)["created"]), 1)

	def test_salary_slip_submit_marks_employee_rows_paid(self):
		b, _ = self.book(supplier_amounts=(), employee_amount=20000.0)
		member = next(m for m in b.member_summary if m.member_type == "Internal")
		slip = frappe._dict(docstatus=1, earnings=[frappe._dict(additional_salary=member.booking_voucher)])
		booking.on_salary_slip(slip)
		self.assertEqual(frappe.db.get_value("Incentive Ledger", {"booking_voucher": member.booking_voucher}, "status"), "Paid")
		self.assertEqual(frappe.db.get_value("Incentive Payout Batch", b.name, "status"), "Closed")
		slip.docstatus = 2
		booking.on_salary_slip(slip)
		self.assertEqual(frappe.db.get_value("Incentive Ledger", {"booking_voucher": member.booking_voucher}, "status"), "Booked")

	def test_missing_settings_are_reported_per_member(self):
		self.seed(employee_amount=0)
		b = self.approved_batch()
		frappe.db.set_value("General Settings", "General Settings", "si_commission_expense_account", None)
		frappe.get_cached_doc("General Settings").clear_cache()
		res = booking.create_vouchers(b.name)
		self.assertEqual(res["created"], [])
		self.assertIn("Commission Expense Account", res["failed"][0])

	def test_cancelling_a_booked_batch_is_blocked(self):
		b, _ = self.book(employee_amount=0)
		self.assertRaises(frappe.ValidationError, apply_workflow, frappe.get_doc("Incentive Payout Batch", b.name), "Cancel")
