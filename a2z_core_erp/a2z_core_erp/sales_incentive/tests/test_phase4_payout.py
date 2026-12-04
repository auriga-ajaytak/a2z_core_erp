import datetime
import unittest

import frappe
from frappe.model.workflow import apply_workflow
from frappe.tests.utils import FrappeTestCase
from frappe.utils import today

from a2z_core_erp.a2z_core_erp.sales_incentive.payout import compute_cutoff, defer_negative_members, get_earnings, summarise

D = datetime.date


def row(name, amount, action="Include", claw=False, mt="External", sup=None, emp=None):
	return {"member_type": mt, "supplier": sup or ("S-" + name), "employee": emp, "member_name": name, "amount": amount, "action": action, "clawback": claw}


class TestPureRules(unittest.TestCase):
	def test_d01_cutoff_rules(self):
		self.assertEqual(compute_cutoff(D(2026, 12, 1), "Calendar Month-end"), D(2026, 12, 31))
		self.assertEqual(compute_cutoff(D(2026, 2, 1), "Calendar Month-end"), D(2026, 2, 28))
		self.assertEqual(compute_cutoff(D(2026, 12, 1), "Fixed Day of Month", 25), D(2026, 12, 25))
		self.assertEqual(compute_cutoff(D(2026, 2, 1), "Fixed Day of Month", 28), D(2026, 2, 28))

	def test_d04_d05_hold_and_exclude_leave_the_total(self):
		r = summarise([row("A", 1000), row("A", 500, "Hold"), row("A", 300, "Exclude")])
		self.assertEqual((r["total_earned"], r["net_payable"]), (1000, 1000))

	def test_d06_clawback_netted_against_earnings(self):
		r = summarise([row("A", 1000), row("A", -400, claw=True)])
		self.assertEqual((r["total_earned"], r["total_clawback"], r["net_payable"]), (1000, 400, 600))
		self.assertEqual(r["members"][0]["clawback_netted"], 400)

	def test_d06_negative_net_books_nothing(self):
		r = summarise([row("A", 100), row("A", -150, claw=True)])
		self.assertEqual((r["net_payable"], r["members"][0]["short"]), (0, 50))

	def test_negative_earning_rows_reduce_earned(self):  # partial credit note before payout
		self.assertEqual(summarise([row("A", 1000), row("A", -100)])["net_payable"], 900)

	def test_members_netted_separately(self):
		r = summarise([row("A", 1000), row("B", 500), row("B", -200, claw=True)])
		self.assertEqual(r["net_payable"], 1300)

	def test_negative_members_are_deferred_not_batched(self):
		earn, claw, deferred = defer_negative_members([row("A", 100), row("B", 500)], [row("A", -150, claw=True)])
		self.assertEqual([e["member_name"] for e in earn], ["B"])
		self.assertEqual(claw, [])
		self.assertEqual(len(deferred), 1)


class TestPayoutBatch(FrappeTestCase):
	def setUp(self):
		self.company = "A2Z Infraservices Limited"
		invoice = frappe.db.get_value("Sales Invoice", {"company": self.company, "docstatus": 1}, "name")
		if not invoice:
			self.skipTest("No submitted invoice on this site")
		self.seed_earned_rows(invoice)

	def tearDown(self):
		frappe.db.rollback()

	def seed_earned_rows(self, invoice):
		"""Own earned rows (rolled back), so the tests never depend on batches users made."""
		self.suppliers = frappe.get_all("Supplier", pluck="name", limit=2, order_by="name")
		rows = zip(self.suppliers * 2, (700.0, 300.0, 250.0, 150.0))
		for supplier, amount in rows:
			frappe.get_doc(
				{"doctype": "Incentive Ledger", "company": self.company, "sales_invoice": invoice, "realisation_date": "2026-12-01", "member_type": "External",
				 "supplier": supplier, "member_name": supplier, "amount": amount, "status": "Earned"}
			).insert(ignore_permissions=True, ignore_links=True)

	def batch(self, month="2031-03-01"):
		return frappe.get_doc({"doctype": "Incentive Payout Batch", "company": self.company, "payout_month": month}).insert()

	def filled(self):
		b = self.batch()
		get_earnings(b.name)
		return frappe.get_doc("Incentive Payout Batch", b.name)

	def ledger_status(self, name):
		return frappe.db.get_value("Incentive Ledger", name, "status")

	def test_d01_get_earnings_picks_earned_rows_and_marks_in_batch(self):
		b = self.filled()
		self.assertEqual(str(b.cut_off_date), "2031-03-31")
		self.assertGreater(len(b.items), 0)
		self.assertEqual({self.ledger_status(i.ledger_row) for i in b.items if i.ledger_status == "Earned"}, {"In Batch"})
		self.assertEqual(round(b.net_payable, 2), round(sum(i.amount for i in b.items if i.action == "Include"), 2))
		self.assertEqual(round(sum(m.net_payable for m in b.member_summary), 2), round(b.net_payable, 2))

	def test_second_open_batch_for_same_month_blocked(self):
		self.batch()
		self.assertRaises(frappe.ValidationError, self.batch, "2031-03-15")

	def test_rows_in_a_batch_are_not_picked_by_another(self):
		first = self.filled()
		second = self.batch("2031-04-01")
		get_earnings(second.name)
		picked = {i.ledger_row for i in first.items}
		self.assertFalse(picked & {i.ledger_row for i in frappe.get_doc("Incentive Payout Batch", second.name).items})

	def test_d02_d03_certify_then_approve_stamps_and_statuses(self):
		b = self.filled()
		hold, exclude = b.items[0], b.items[1] if len(b.items) > 1 else None
		b = apply_workflow(b, "Certify")
		self.assertEqual((b.status, b.certified_by), ("Certified", frappe.session.user))
		b = frappe.get_doc("Incentive Payout Batch", b.name)
		b.items[0].action, b.items[0].reason = "Hold", "Query on deduction"
		if exclude:
			b.items[1].action, b.items[1].reason = "Exclude", "Not payable"
		b.save()
		b = apply_workflow(frappe.get_doc("Incentive Payout Batch", b.name), "Approve")
		self.assertEqual((b.status, b.approved_by), ("Approved", frappe.session.user))
		self.assertEqual(self.ledger_status(b.items[0].ledger_row), "Held")
		self.assertIsNone(frappe.db.get_value("Incentive Ledger", b.items[0].ledger_row, "payout_batch"))
		if exclude:
			self.assertEqual(self.ledger_status(b.items[1].ledger_row), "Excluded")
		included = [i for i in b.items if i.action == "Include" and i.ledger_status != "Clawback Pending"]
		self.assertTrue(all(self.ledger_status(i.ledger_row) == "Approved" for i in included))

	def test_d04_hold_and_exclude_need_a_reason(self):
		b = self.filled()
		b.items[0].action = "Hold"
		self.assertRaises(frappe.ValidationError, b.save)

	def test_certified_rows_cannot_be_changed_or_added(self):
		b = apply_workflow(self.filled(), "Certify")
		b = frappe.get_doc("Incentive Payout Batch", b.name)
		b.items[0].amount = b.items[0].amount + 1
		self.assertRaises(frappe.ValidationError, b.save)

	def test_approved_batch_is_submitted_and_locked(self):
		b = apply_workflow(apply_workflow(self.filled(), "Certify"), "Approve")
		self.assertEqual((b.status, b.docstatus), ("Approved", 1))
		b = frappe.get_doc("Incentive Payout Batch", b.name)
		b.company = "Some Other Company"
		self.assertRaises(frappe.ValidationError, b.save)  # company can no longer be edited
		b = frappe.get_doc("Incentive Payout Batch", b.name)
		b.items[0].action, b.items[0].reason = "Exclude", "late change"
		self.assertRaises(frappe.ValidationError, b.save)

	def test_batch_is_not_submitted_before_approval(self):
		b = apply_workflow(self.filled(), "Certify")
		self.assertEqual((b.status, b.docstatus), ("Certified", 0))

	def test_cancelling_approved_batch_frees_rows(self):
		b = apply_workflow(apply_workflow(self.filled(), "Certify"), "Approve")
		names = [i.ledger_row for i in b.items]
		b = apply_workflow(frappe.get_doc("Incentive Payout Batch", b.name), "Cancel")
		self.assertEqual((b.status, b.docstatus), ("Cancelled", 2))
		self.assertEqual(frappe.db.count("Incentive Ledger", {"name": ("in", names), "status": ("in", ("Approved", "Recovered", "In Batch", "Excluded"))}), 0)
		self.assertEqual(frappe.db.count("Incentive Ledger", {"name": ("in", names), "payout_batch": ("is", "set")}), 0)
		self.batch("2031-03-01")  # the month is free again

	def test_booked_batch_cannot_be_cancelled(self):
		b = apply_workflow(apply_workflow(self.filled(), "Certify"), "Approve")
		frappe.db.set_value("Incentive Payout Batch", b.name, "status", "Booked")
		b = frappe.get_doc("Incentive Payout Batch", b.name)
		self.assertRaises(frappe.ValidationError, b.cancel)

	def test_send_back_returns_to_draft_and_clears_stamps(self):
		b = apply_workflow(self.filled(), "Certify")
		b = apply_workflow(frappe.get_doc("Incentive Payout Batch", b.name), "Send Back")
		self.assertEqual((b.status, b.certified_by), ("Draft", None))

	def test_deleting_a_draft_batch_frees_its_rows(self):
		b = self.filled()
		names = [i.ledger_row for i in b.items]
		frappe.delete_doc("Incentive Payout Batch", b.name, force=1)
		self.assertTrue(all(self.ledger_status(n) in ("Earned", "Held", "Clawback Pending") for n in names))
		self.assertEqual(frappe.db.count("Incentive Ledger", {"name": ("in", names), "payout_batch": ("is", "set")}), 0)

	def test_d06_clawback_is_netted_and_marked_recovered(self):
		src = frappe.get_all("Incentive Ledger", filters={"company": self.company, "status": "Earned", "supplier": self.suppliers[0]}, fields=["*"], limit=1)[0]
		claw = frappe.get_doc({k: v for k, v in {**src, "doctype": "Incentive Ledger", "amount": -10, "status": "Clawback Pending", "reason": "test"}.items()
			if k not in ("name", "creation", "modified", "owner", "modified_by", "idx", "docstatus")}).insert(ignore_permissions=True, ignore_links=True)
		b = self.filled()
		self.assertIn(claw.name, [i.ledger_row for i in b.items])
		self.assertGreater(b.total_clawback, 0)
		b = apply_workflow(apply_workflow(b, "Certify"), "Approve")
		self.assertEqual(self.ledger_status(claw.name), "Recovered")

	def test_get_earnings_only_on_draft(self):
		b = apply_workflow(self.filled(), "Certify")
		self.assertRaises(frappe.ValidationError, get_earnings, b.name)
