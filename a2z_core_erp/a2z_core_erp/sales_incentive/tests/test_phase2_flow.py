"""DB tests on rolled-back data: they reuse an existing submitted Sales Invoice and Payment Entry."""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, today

from a2z_core_erp.a2z_core_erp.sales_incentive import engine, realisation, snapshot
from a2z_core_erp.a2z_core_erp.sales_incentive.calculator import receipt_earning, split_among_members

PE = "Payment Entry"


class Phase2Base(FrappeTestCase):
	def setUp(self):
		self.pe_name, self.si_name, self.allocated = self._find_pair()
		if not self.pe_name:
			self.skipTest("No suitable submitted Payment Entry / Sales Invoice on this site")
		self.si = frappe.get_doc("Sales Invoice", self.si_name)
		self.company = self.si.company
		self.employees = frappe.get_all("Employee", filters={"status": "Active", "company": self.company}, pluck="name", limit=3)
		frappe.db.set_value("Customer", self.si.customer, "custom_entity", self.company)
		# user-made policies for this site would trip the overlap rule; closed here, rolled back in tearDown
		frappe.db.set_value(
			"Sales Incentive Policy",
			{"entity": self.company, "client_site": self.si.customer, "status": ("in", ("Draft", "Pending Approval", "Active"))},
			"status",
			"Closed",
		)
		self.policy = self._make_policy()
		snapshot_doc = frappe.get_doc("Sales Invoice", self.si_name)
		snapshot.apply_policy(snapshot_doc, self.policy)
		self._store_snapshot(snapshot_doc)
		frappe.db.set_value(PE, self.pe_name, "clearance_date", None)

	def tearDown(self):
		frappe.db.rollback()

	def _find_pair(self):
		refs = frappe.get_all(
			"Payment Entry Reference",
			filters={"parenttype": PE, "reference_doctype": "Sales Invoice", "allocated_amount": (">", 0)},
			fields=["parent", "reference_name", "allocated_amount"],
			order_by="creation desc",
			limit=400,
		)
		by_pe = {}
		for r in refs:
			by_pe.setdefault(r.parent, []).append(r)
		for pe_name, rows in by_pe.items():
			if len(rows) != 1:
				continue
			pe = frappe.db.get_value(PE, pe_name, ["docstatus", "payment_type", "party_type", "paid_to"], as_dict=True)
			if pe.docstatus != 1 or pe.payment_type != "Receive" or pe.party_type != "Customer":
				continue
			if frappe.db.count("Payment Entry Deduction", {"parent": pe_name}):
				continue
			if frappe.db.get_value("Account", pe.paid_to, "account_type") != "Bank":
				continue
			si = frappe.db.get_value("Sales Invoice", rows[0].reference_name, ["docstatus", "is_return", "posting_date", "incentive_policy"], as_dict=True)
			if si and not si.incentive_policy and si.docstatus == 1 and not si.is_return and str(si.posting_date) >= "2026-04-01":
				return pe_name, rows[0].reference_name, flt(rows[0].allocated_amount)
		return None, None, 0

	def _make_policy(self):
		team = [
			{"member_type": "Internal", "employee": self.employees[0], "assigned_as": "Technical", "allocation_percent": 60},
			{"member_type": "Internal", "employee": self.employees[1], "assigned_as": "HR", "allocation_percent": 40},
		]
		p = frappe.get_doc(
			{
				"doctype": "Sales Incentive Policy",
				"entity": self.company,
				"client_site": self.si.customer,
				"referred_by": "Internal",
				"applied_management_fee": 8,
				"effective_from": self.si.posting_date,
				"commission_team": team,
			}
		).insert()
		p.db_set("status", "Active")
		return p.name

	def _store_snapshot(self, doc):
		for f in snapshot.SNAPSHOT_FIELDS:
			frappe.db.set_value("Sales Invoice", self.si_name, f, doc.get(f))
		frappe.db.delete("Sales Invoice Incentive Member", {"parent": self.si_name})
		for i, row in enumerate(doc.incentive_team, 1):
			d = {f: row.get(f) for f in snapshot.TEAM_FIELDS}
			d.update(doctype="Sales Invoice Incentive Member", parent=self.si_name, parenttype="Sales Invoice", parentfield="incentive_team", idx=i)
			frappe.get_doc(d).insert(ignore_permissions=True)

	def entries(self):
		return frappe.get_all("Incentive Realisation Entry", filters={"sales_invoice": self.si_name}, fields=["*"])

	def ledger(self, **filters):
		return frappe.get_all("Incentive Ledger", filters={"sales_invoice": self.si_name, **filters}, fields=["*"], order_by="creation")

	def expected(self, received):
		base, denominator = engine._adjusted_figures(frappe.db.get_value("Sales Invoice", self.si_name, ["name", "net_total", "grand_total"], as_dict=True))
		share = min(received / denominator, 1)
		rate = frappe.db.get_value("Sales Invoice", self.si_name, "incentive_rate")
		members = [{"allocation_percent": 60, "reason": None}, {"allocation_percent": 40, "reason": None}]
		return split_among_members(receipt_earning(base, rate, share), members)


class TestSnapshot(Phase2Base):
	def test_b01_policy_picked_and_frozen(self):
		doc = frappe.get_doc("Sales Invoice", self.si_name)
		snapshot.clear_snapshot(doc)
		snapshot.freeze_policy_on_invoice(doc)
		self.assertEqual(doc.incentive_policy, self.policy)
		self.assertEqual(flt(doc.incentive_base), flt(doc.net_total, 2))
		self.assertEqual(flt(doc.incentive_pool), flt(doc.net_total * doc.incentive_rate / 100, 2))
		self.assertEqual(len(doc.incentive_team), 2)

	def test_b02_no_policy_leaves_invoice_clean(self):
		doc = frappe.get_doc("Sales Invoice", self.si_name)
		frappe.db.set_value("Sales Incentive Policy", self.policy, "status", "Closed")
		snapshot.freeze_policy_on_invoice(doc)
		self.assertFalse(doc.incentive_policy)
		self.assertEqual(len(doc.incentive_team), 0)

	def test_credit_note_never_gets_policy(self):
		doc = frappe.get_doc("Sales Invoice", self.si_name)
		doc.is_return = 1
		snapshot.freeze_policy_on_invoice(doc)
		self.assertFalse(doc.incentive_policy)

	def test_b03_policy_change_does_not_touch_frozen_invoice(self):
		frappe.db.set_value("Sales Incentive Policy", self.policy, "net_commission_rate", 9.9)
		self.assertNotEqual(frappe.db.get_value("Sales Invoice", self.si_name, "incentive_rate"), 9.9)
		from a2z_core_erp.a2z_core_erp.sales_incentive.policy import get_stale_invoice_count

		self.assertEqual(get_stale_invoice_count(self.policy)["older"], 1)

	def test_b05_expired_policy_not_picked(self):
		frappe.db.set_value("Sales Incentive Policy", self.policy, "effective_to", add_days(self.si.posting_date, -1))
		self.assertIsNone(snapshot.find_policy(self.company, self.si.customer, self.si.posting_date))


class TestRealisation(Phase2Base):
	def test_c01_awaiting_clearance_earns_nothing(self):
		realisation.sync_payment_entry(self.pe_name)
		entries = self.entries()
		self.assertEqual([e.status for e in entries], ["Awaiting Clearance"])
		self.assertEqual(self.ledger(), [])

	def test_c01_realised_on_clearance_earns_share(self):
		frappe.db.set_value(PE, self.pe_name, "clearance_date", today())
		realisation.check_pending_realisations()  # the daily safety job path
		entry = self.entries()[0]
		self.assertEqual(entry.status, "Realised")
		self.assertEqual(str(entry.realisation_date), today())
		rows = self.ledger()
		self.assertEqual([r.amount for r in rows], self.expected(self.allocated))
		self.assertTrue(all(r.status == "Earned" for r in rows))

	def test_idempotent(self):
		frappe.db.set_value(PE, self.pe_name, "clearance_date", today())
		realisation.sync_payment_entry(self.pe_name)
		realisation.sync_payment_entry(self.pe_name)
		engine.recalculate_invoice(self.si_name)
		self.assertEqual(len(self.ledger()), 2)

	def test_late_clearance_updates_waiting_entry(self):
		realisation.sync_payment_entry(self.pe_name)
		frappe.db.set_value(PE, self.pe_name, "clearance_date", today())
		self.assertIn(("Payment Entry", self.pe_name), realisation.pending_vouchers())
		realisation.check_pending_realisations()
		self.assertEqual(self.entries()[0].status, "Realised")
		self.assertEqual(len(self.entries()), 1)

	def test_c04_second_receipt_adds_only_remaining_share(self):
		frappe.db.set_value(PE, self.pe_name, "clearance_date", today())
		realisation.sync_payment_entry(self.pe_name)
		first = self.entries()[0]
		extra = frappe.get_doc(
			{
				"doctype": "Incentive Realisation Entry", "sales_invoice": self.si_name, "company": self.company,
				"client_site": self.si.customer, "source_voucher_type": PE, "source_voucher": "TEST-EXTRA",
				"status": "Realised", "amount_settled": 10**9, "amount_received": 10**9,
				"realisation_date": add_days(today(), 1),
			}
		).insert(ignore_permissions=True, ignore_links=True)
		engine.recalculate_invoice(self.si_name)
		total = sum(r.amount for r in self.ledger(realisation_entry=extra.name))
		pool = frappe.db.get_value("Sales Invoice", self.si_name, "incentive_pool")
		first_total = sum(r.amount for r in self.ledger(realisation_entry=first.name))
		self.assertAlmostEqual(first_total + total, pool, places=1)  # never above the pool

	def test_f01_cancelled_payment_reverses_earning(self):
		frappe.db.set_value(PE, self.pe_name, "clearance_date", today())
		realisation.sync_payment_entry(self.pe_name)
		frappe.db.set_value(PE, self.pe_name, "docstatus", 2)
		realisation.sync_payment_entry(self.pe_name)
		self.assertEqual(self.entries()[0].status, "Reversed")
		self.assertEqual(round(sum(r.amount for r in self.ledger()), 2), 0)
		self.assertTrue(all(r.status == "Reversed" for r in self.ledger()))

	def test_b04_exited_employee_gets_zero_row_with_reason(self):
		emp = self.employees[0]
		frappe.db.set_value("Employee", emp, {"status": "Left", "relieving_date": add_days(today(), -1)})
		frappe.db.set_value(PE, self.pe_name, "clearance_date", today())
		realisation.sync_payment_entry(self.pe_name)
		rows = {r.employee: r for r in self.ledger()}
		self.assertEqual(rows[emp].amount, 0)
		self.assertEqual(rows[emp].status, "Not Eligible")
		self.assertEqual(rows[emp].reason, "Employee Exited")
		self.assertGreater(rows[self.employees[1]].amount, 0)  # share not redistributed
		self.assertEqual(rows[self.employees[1]].amount, self.expected(self.allocated)[1])

	def test_unlisted_account_goes_to_exception(self):
		other = frappe.get_all("Account", filters={"account_type": "Bank", "is_group": 0, "name": ("!=", frappe.db.get_value(PE, self.pe_name, "paid_to"))}, pluck="name", limit=1)[0]
		gs = frappe.get_doc("General Settings")
		gs.set("si_eligible_receipt_accounts", [{"account": other}])  # only this account is eligible
		gs.save()
		frappe.db.set_value(PE, self.pe_name, "clearance_date", today())
		realisation.sync_payment_entry(self.pe_name)
		entry = self.entries()[0]
		self.assertEqual((entry.status, entry.review_needed, entry.amount_received), ("Exception", 1, 0))
		self.assertEqual(self.ledger(), [])

	def test_payment_with_deductions_goes_to_exception(self):
		frappe.get_doc(
			{"doctype": "Payment Entry Deduction", "parent": self.pe_name, "parenttype": PE, "parentfield": "deductions",
			 "account": frappe.db.get_value(PE, self.pe_name, "paid_to"), "cost_center": frappe.db.get_value("Company", self.company, "cost_center"), "amount": 1}
		).insert(ignore_permissions=True)
		frappe.db.set_value(PE, self.pe_name, "clearance_date", today())
		realisation.sync_payment_entry(self.pe_name)
		self.assertEqual(self.entries()[0].status, "Exception")
		self.assertEqual(self.ledger(), [])

	def test_realisation_entry_cannot_be_deleted(self):
		realisation.sync_payment_entry(self.pe_name)
		self.assertRaises(frappe.ValidationError, frappe.delete_doc, "Incentive Realisation Entry", self.entries()[0].name, force=1)

	def test_manual_check_needs_finance_role(self):
		self.assertRaises(frappe.PermissionError, realisation.run_realisation_check)
