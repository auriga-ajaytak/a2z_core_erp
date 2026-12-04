"""Pure calculator tests using the worked numbers of the Solution Design (no database)."""

import unittest
from datetime import date

from a2z_core_erp.a2z_core_erp.sales_incentive.calculator import (
	member_reason,
	realisation_shares,
	receipt_earning,
	split_among_members,
)

BASE, RATE, GRAND = 1000000, 1, 1180000  # pool = 10,000


def earned(received, base=BASE, denominator=GRAND):
	return [receipt_earning(base, RATE, s) for s in realisation_shares(received, denominator)]


class TestCalculator(unittest.TestCase):
	def test_c01_full_payment(self):
		self.assertEqual(earned([1180000]), [10000.0])

	def test_c03_partial_payment(self):
		self.assertEqual(earned([590000]), [5000.0])

	def test_c04_multiple_part_payments_never_pass_pool(self):
		self.assertEqual(earned([590000, 590000, 590000]), [5000.0, 5000.0, 0.0])

	def test_design_two_receipts_with_tds_and_penalty(self):
		self.assertEqual(earned([590000, 560000]), [5000.0, 4745.76])

	def test_c05_written_off_part_lapses(self):
		self.assertEqual(earned([1062000]), [9000.0])

	def test_c06_payment_net_of_credit_note(self):
		# CN net 1,00,000 + GST 18,000: base 9,00,000, denominator 11,80,000 - 1,18,000
		self.assertEqual(earned([1062000], base=900000, denominator=1062000), [9000.0])

	def test_c07_tds_deducted(self):
		self.assertEqual(earned([1160000]), [9830.51])

	def test_c15_excess_receipt_capped(self):
		self.assertEqual(earned([1300000]), [10000.0])

	def test_zero_denominator_is_safe(self):
		self.assertEqual(realisation_shares([100], 0), [0.0])

	def test_b07_b08_split_and_rounding(self):
		members = [{"allocation_percent": 60, "reason": None}, {"allocation_percent": 40, "reason": None}]
		self.assertEqual(split_among_members(4745.76, members), [2847.46, 1898.30])

	def test_b08_last_member_takes_paise(self):
		members = [{"allocation_percent": 33.33, "reason": None}] * 2 + [{"allocation_percent": 33.34, "reason": None}]
		amounts = split_among_members(100.01, members)
		self.assertEqual(round(sum(amounts), 2), 100.01)

	def test_b04_ineligible_member_share_not_redistributed(self):
		members = [{"allocation_percent": 60, "reason": "Employee Exited"}, {"allocation_percent": 40, "reason": None}]
		self.assertEqual(split_among_members(1000, members), [0.0, 400.0])

	def test_nobody_eligible(self):
		self.assertEqual(split_among_members(1000, [{"allocation_percent": 100, "reason": "Not Active"}]), [0.0])

	def test_member_reasons(self):  # B04, A06, A10
		d = date
		m = {"member_type": "Internal", "active": 1, "effective_from": d(2026, 4, 1), "effective_to": d(2026, 9, 30)}
		self.assertIsNone(member_reason(m, d(2026, 5, 1)))
		self.assertEqual(member_reason(m, d(2026, 3, 31)), "Outside Dates")
		self.assertEqual(member_reason(m, d(2026, 10, 1)), "Outside Dates")
		self.assertEqual(member_reason({**m, "active": 0}, d(2026, 5, 1)), "Not Active")
		self.assertEqual(member_reason(m, d(2026, 5, 1), internal_allowed=False), "Internal Not Eligible")
		self.assertEqual(member_reason(m, d(2026, 6, 2), exited_on=d(2026, 6, 1), left=True), "Employee Exited")
		self.assertIsNone(member_reason(m, d(2026, 5, 30), exited_on=d(2026, 6, 1), left=True))
		ext = {**m, "member_type": "External"}
		self.assertIsNone(member_reason(ext, d(2026, 5, 1), internal_allowed=False))
