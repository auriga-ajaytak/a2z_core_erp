"""Pure apportioning tests using the worked numbers of the Solution Design (no database)."""

import datetime
import unittest

from a2z_core_erp.a2z_core_erp.sales_incentive.calculator import realisation_shares, receipt_earning
from a2z_core_erp.a2z_core_erp.sales_incentive.voucher_reader import allocation_dates_from_versions, apportion_journal, apportion_payment

GRAND, BASE, RATE = 1180000, 1000000, 1


def earned(received, denominator=GRAND, base=BASE):
	return [receipt_earning(base, RATE, s) for s in realisation_shares([received], denominator)]


class TestApportion(unittest.TestCase):
	def test_c01_plain_payment(self):
		line = apportion_payment({"SI1": 1180000}, 0, [])["SI1"]
		self.assertEqual((line["settled"], line["received"]), (1180000, 1180000))

	def test_c05_write_off_is_not_received(self):
		ded = [{"type": "Write-off", "account": "Write Off", "amount": 118000}]
		line = apportion_payment({"SI1": 1180000}, 0, ded)["SI1"]
		self.assertEqual(line["received"], 1062000)
		self.assertEqual(earned(line["received"]), [9000.0])

	def test_c06_credit_note_netted_on_payment(self):
		line = apportion_payment({"SI1": 1180000}, 118000, [])["SI1"]
		self.assertEqual(line["received"], 1062000)
		self.assertEqual(earned(line["received"], denominator=1062000, base=900000), [9000.0])

	def test_c07_tds_deducted(self):
		ded = [{"type": "TDS", "account": "TDS", "amount": 20000}]
		line = apportion_payment({"SI1": 1180000}, 0, ded)["SI1"]
		self.assertEqual(line["received"], 1160000)
		self.assertEqual(earned(line["received"]), [9830.51])

	def test_c08_c09_gst_tds_and_penalty_together(self):
		ded = [{"type": "TDS", "account": "a", "amount": 20000}, {"type": "Penalty or LD", "account": "b", "amount": 10000}]
		line = apportion_payment({"SI1": 590000}, 0, ded)["SI1"]
		self.assertEqual(line["received"], 560000)

	def test_c12_multi_invoice_deductions_shared_by_settled_amount(self):
		ded = [{"type": "TDS", "account": "TDS", "amount": 30000}]
		lines = apportion_payment({"SI1": 600000, "SI2": 400000}, 0, ded)
		self.assertEqual((lines["SI1"]["received"], lines["SI2"]["received"]), (582000, 388000))
		self.assertEqual((lines["SI1"]["deductions"][0]["amount"], lines["SI2"]["deductions"][0]["amount"]), (18000, 12000))
		self.assertEqual(lines["SI1"]["received"] + lines["SI2"]["received"] + 30000, 1000000)

	def test_c15_excess_never_above_settled(self):
		line = apportion_payment({"SI1": 1180000}, 0, [])["SI1"]
		self.assertLessEqual(line["received"], line["settled"])

	def test_c02_journal_bank_debit_shared(self):
		lines = apportion_journal({"SI1": 1180000}, 1180000, [])
		self.assertEqual(lines["SI1"]["received"], 1180000)

	def test_c13_set_off_has_no_bank_money(self):
		ded = [{"type": "Set-off", "account": "Creditors", "amount": 1180000}]
		line = apportion_journal({"SI1": 1180000}, 0, ded)["SI1"]
		self.assertEqual(line["received"], 0)
		self.assertEqual(earned(line["received"]), [0.0])

	def test_c14_security_deposit_lapses_permanently(self):
		ded = [{"type": "Security Deposit or Retention", "account": "SD", "amount": 118000}]
		line = apportion_payment({"SI1": 1180000}, 0, ded)["SI1"]
		self.assertEqual(earned(line["received"]), [9000.0])  # later refund is a new receipt, never counted

	def test_journal_multi_invoice_split(self):
		lines = apportion_journal({"SI1": 600000, "SI2": 400000}, 900000, [])
		self.assertEqual((lines["SI1"]["received"], lines["SI2"]["received"]), (540000, 360000))

	def test_zero_allocation_is_safe(self):
		self.assertEqual(apportion_payment({}, 0, []), {})


class TestAllocationDate(unittest.TestCase):
	def test_direct_payment_has_no_later_allocation(self):
		versions = [(datetime.datetime(2026, 12, 1, 10), {"added": [], "changed": [["docstatus", 0, 1]]})]
		self.assertEqual(allocation_dates_from_versions(versions, "references", {"SI1"}), {})

	def test_advance_reconciled_later_uses_reconciliation_date(self):  # C10
		versions = [(datetime.datetime(2026, 12, 2, 9), {"added": [["references", {"reference_name": "SI1"}]]})]
		self.assertEqual(allocation_dates_from_versions(versions, "references", {"SI1"}), {"SI1": datetime.date(2026, 12, 2)})

	def test_other_invoices_and_tables_ignored(self):
		versions = [(datetime.datetime(2026, 12, 2, 9), {"added": [["references", {"reference_name": "SI2"}], ["deductions", {"reference_name": "SI1"}]]})]
		self.assertEqual(allocation_dates_from_versions(versions, "references", {"SI1"}), {})
