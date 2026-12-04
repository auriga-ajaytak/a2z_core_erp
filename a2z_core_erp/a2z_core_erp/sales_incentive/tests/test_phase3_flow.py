"""Phase 3 tests. Invoices, payments and journal entries are created inside the test transaction
(copied from an existing incentive invoice) and rolled back afterwards."""

import datetime

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt, today

from a2z_core_erp.a2z_core_erp.sales_incentive import realisation
from a2z_core_erp.a2z_core_erp.sales_incentive.realisation import entry_values

SRC = "A2ZHR/27/12/0001"
BANK = "Bank Account - AIL"
TDS = "TDS Receivable 25-26 - AIL"


class TestEntryValues(FrappeTestCase):
	"""Status and realisation date rules without documents."""

	def facts(self, **kw):
		d = {"account": BANK, "account_type": "Bank", "posting_date": datetime.date(2026, 6, 1),
			"clearance_date": datetime.date(2026, 6, 5), "exception": None, "review": False}
		d.update(kw)
		return d

	line = {"settled": 100, "received": 90, "deductions": []}

	def test_bank_realised_on_clearance(self):
		v = entry_values(self.facts(), self.line, {BANK})
		self.assertEqual((v["status"], v["realisation_date"], v["amount_received"]), ("Realised", datetime.date(2026, 6, 5), 90))

	def test_bank_waits_for_clearance(self):
		self.assertEqual(entry_values(self.facts(clearance_date=None), self.line, {BANK})["status"], "Awaiting Clearance")

	def test_cash_realised_on_voucher_date(self):  # no clearance needed
		v = entry_values(self.facts(account="Cash", account_type="Cash", clearance_date=None), self.line, {BANK})
		self.assertEqual(v["status"], "Exception")  # cash not listed as eligible
		v = entry_values(self.facts(account="Cash", account_type="Cash", clearance_date=None), self.line, {"Cash"})
		self.assertEqual((v["status"], v["realisation_date"]), ("Realised", datetime.date(2026, 6, 1)))

	def test_c10_advance_allocated_later_uses_later_date(self):
		v = entry_values(self.facts(), self.line, {BANK}, allocated_on=datetime.date(2026, 7, 1))
		self.assertEqual(v["realisation_date"], datetime.date(2026, 7, 1))
		v = entry_values(self.facts(), self.line, {BANK}, allocated_on=datetime.date(2026, 6, 2))
		self.assertEqual(v["realisation_date"], datetime.date(2026, 6, 5))

	def test_set_off_lapses_without_clearance(self):
		v = entry_values(self.facts(account=None, account_type=None, clearance_date=None, lapse_only=True), self.line, set())
		self.assertEqual((v["status"], v["amount_received"], v["realisation_date"]), ("Realised", 0, datetime.date(2026, 6, 1)))

	def test_exception_and_review(self):
		v = entry_values(self.facts(exception="x"), self.line, {BANK})
		self.assertEqual((v["status"], v["review_needed"], v["amount_received"]), ("Exception", 1, 0))
		self.assertEqual(entry_values(self.facts(review=True), self.line, {BANK})["review_needed"], 1)


class Phase3Base(FrappeTestCase):
	def setUp(self):
		if not frappe.db.exists("Sales Invoice", SRC):
			self.skipTest("Source invoice not on this site")
		self.src = frappe.get_doc("Sales Invoice", SRC)
		if not self.src.incentive_policy:
			self.skipTest("Source invoice has no policy")

	def tearDown(self):
		frappe.db.rollback()

	def invoice(self, net=1000000):
		d = frappe.copy_doc(self.src)
		d.docstatus, d.status = 0, "Draft"  # copy_doc keeps docstatus while tests run
		d.set("payment_schedule", [])  # copied due dates would fall before today's posting date
		d.posting_date = today()
		d.set_posting_time = 0
		d.due_date = today()
		d.items[0].rate = net
		d.items[0].amount = net
		for t in d.taxes:
			t.charge_type, t.rate = "On Net Total", 18
		d.insert()
		d.submit()
		d.reload()
		return d

	def payment(self, invoice, amount, deduction=0, account=BANK, clear=True):
		from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

		pe = get_payment_entry("Sales Invoice", invoice, party_amount=amount, bank_account=account)
		pe.paid_to = account
		pe.company_address = frappe.db.get_value("Sales Invoice", invoice, "company_address")
		pe.reference_no, pe.reference_date = "T3-" + invoice[-4:], today()
		pe.paid_amount = pe.received_amount = amount - deduction
		pe.references[0].allocated_amount = amount
		if deduction:
			pe.set("deductions", [{"account": TDS, "cost_center": "Main - AIL", "amount": deduction}])
		pe.insert()
		pe.submit()
		if clear:
			frappe.db.set_value("Payment Entry", pe.name, "clearance_date", today())
		return pe

	def journal(self, lines, clear=True):
		je = frappe.get_doc(
			{"doctype": "Journal Entry", "voucher_type": "Bank Entry", "company": self.src.company, "posting_date": today(),
			 "cheque_no": "JE-T3", "cheque_date": today(), "accounts": [dict(cost_center="Main - AIL", **l) for l in lines]}
		)
		je.insert()
		je.submit()
		if clear:
			frappe.db.set_value("Journal Entry", je.name, "clearance_date", today())
		return je

	def customer_line(self, invoice, amount):
		return {"account": invoice.debit_to, "party_type": "Customer", "party": invoice.customer,
			"credit_in_account_currency": amount, "reference_type": "Sales Invoice", "reference_name": invoice.name}

	def sync(self, voucher_type, name):
		realisation.sync_voucher(voucher_type, name)

	def entries(self, **f):
		return frappe.get_all("Incentive Realisation Entry", filters=f, fields=["*"], order_by="creation")

	def earned(self, invoice):
		return flt(sum(r.amount for r in frappe.get_all("Incentive Ledger", filters={"sales_invoice": invoice}, fields=["amount"])), 2)


class TestPaymentDeductions(Phase3Base):
	def test_c07_mapped_tds_deduction_is_lost(self):  # pool 15,000; TDS 20,000 of 11,80,000
		si = self.invoice()
		pe = self.payment(si.name, 1180000, deduction=20000)
		self.sync("Payment Entry", pe.name)
		e = self.entries(sales_invoice=si.name)[0]
		self.assertEqual((e.status, e.amount_received), ("Realised", 1160000))
		self.assertEqual([(d.deduction_type, d.amount_lost) for d in frappe.get_doc("Incentive Realisation Entry", e.name).deductions], [("TDS", 20000)])
		self.assertEqual(self.earned(si.name), 14745.76)

	def test_c05_write_off_part_lapses(self):  # 90% received
		si = self.invoice()
		pe = self.payment(si.name, 1180000, deduction=118000)
		frappe.db.set_value("Payment Entry Deduction", {"parent": pe.name}, "account", "Write Off - AIL")
		self.sync("Payment Entry", pe.name)
		self.assertEqual(self.earned(si.name), 13500.0)

	def test_unmapped_deduction_account_is_exception(self):
		si = self.invoice()
		pe = self.payment(si.name, 1180000, deduction=1000)
		frappe.db.set_value("Payment Entry Deduction", {"parent": pe.name}, "account", "TDS recoverable Old - AIL")
		self.sync("Payment Entry", pe.name)
		e = self.entries(sales_invoice=si.name)[0]
		self.assertEqual(e.status, "Exception")
		self.assertIn("Deduction Account Map", e.exception_reason)
		self.assertEqual(self.earned(si.name), 0)


class TestJournalEntry(Phase3Base):
	def test_c02_full_payment_by_journal_entry(self):
		si = self.invoice()
		je = self.journal([{"account": BANK, "debit_in_account_currency": 1180000}, self.customer_line(si, 1180000)], clear=False)
		self.sync("Journal Entry", je.name)
		self.assertEqual(self.entries(sales_invoice=si.name)[0].status, "Awaiting Clearance")
		frappe.db.set_value("Journal Entry", je.name, "clearance_date", today())
		realisation.check_pending_realisations()
		self.assertEqual(self.entries(sales_invoice=si.name)[0].status, "Realised")
		self.assertEqual(self.earned(si.name), 15000.0)

	def test_c05_journal_with_tds_line(self):
		si = self.invoice()
		je = self.journal([{"account": BANK, "debit_in_account_currency": 1160000}, {"account": TDS, "debit_in_account_currency": 20000},
			self.customer_line(si, 1180000)])
		self.sync("Journal Entry", je.name)
		self.assertEqual(self.earned(si.name), 14745.76)

	def test_c13_set_off_against_payables_lapses(self):
		si = self.invoice()
		supplier = frappe.get_all("Supplier", pluck="name", limit=1)[0]
		creditors = frappe.db.get_value("Company", si.company, "default_payable_account")
		je = self.journal([{"account": creditors, "party_type": "Supplier", "party": supplier, "debit_in_account_currency": 1180000},
			self.customer_line(si, 1180000)])
		self.sync("Journal Entry", je.name)
		e = self.entries(sales_invoice=si.name)[0]
		self.assertEqual((e.status, e.amount_received), ("Realised", 0))
		self.assertEqual(self.earned(si.name), 0)

	def test_c11_unreferenced_receipt_goes_to_exception_queue(self):
		line = {"account": self.src.debit_to, "party_type": "Customer", "party": self.src.customer, "credit_in_account_currency": 5000, "is_advance": "Yes"}
		je = self.journal([{"account": BANK, "debit_in_account_currency": 5000}, line])
		self.sync("Journal Entry", je.name)
		e = self.entries(source_voucher=je.name)[0]
		self.assertEqual((e.status, e.sales_invoice, e.client_site), ("Exception", None, self.src.customer))
		self.assertIn("Unreferenced", e.exception_reason)

	def test_cancelled_journal_entry_reverses(self):
		si = self.invoice()
		je = self.journal([{"account": BANK, "debit_in_account_currency": 1180000}, self.customer_line(si, 1180000)])
		self.sync("Journal Entry", je.name)
		je.reload()
		je.cancel()
		self.sync("Journal Entry", je.name)
		self.assertEqual(self.entries(sales_invoice=si.name)[0].status, "Reversed")
		self.assertEqual(self.earned(si.name), 0)


class TestMultiInvoiceAndCreditNote(Phase3Base):
	def test_c12_one_payment_for_two_invoices_is_flagged_for_review(self):
		a, b = self.invoice(600000), self.invoice(400000)
		pe = self.payment(a.name, a.grand_total, deduction=0)
		pe.reload()
		pe_doc = frappe.get_doc("Payment Entry", pe.name)
		frappe.db.sql("update `tabPayment Entry Reference` set reference_name=%s, allocated_amount=%s where parent=%s", (a.name, a.grand_total, pe.name))
		frappe.get_doc({"doctype": "Payment Entry Reference", "parent": pe.name, "parenttype": "Payment Entry", "parentfield": "references",
			"reference_doctype": "Sales Invoice", "reference_name": b.name, "allocated_amount": b.grand_total, "idx": 2}).insert(ignore_permissions=True)
		self.sync("Payment Entry", pe.name)
		rows = {e.sales_invoice: e for e in self.entries(source_voucher=pe.name)}
		self.assertEqual(set(rows), {a.name, b.name})
		self.assertTrue(all(e.review_needed for e in rows.values()))

	def test_c06_f03_credit_note_after_payment_writes_minus_rows(self):
		from erpnext.controllers.sales_and_purchase_return import make_return_doc

		si = self.invoice()
		pe = self.payment(si.name, 1180000)
		self.sync("Payment Entry", pe.name)
		self.assertEqual(self.earned(si.name), 15000.0)
		cn = make_return_doc("Sales Invoice", si.name)
		cn.items[0].qty = -0.1
		cn.insert()
		cn.submit()  # hook recalculates the original invoice
		self.assertEqual(self.earned(si.name), 13500.0)
		minus = frappe.get_all("Incentive Ledger", filters={"sales_invoice": si.name, "amount": ("<", 0)}, fields=["amount", "status"])
		self.assertEqual(sorted(m.amount for m in minus), [-900.0, -600.0])
