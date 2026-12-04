import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, today

from a2z_core_erp.a2z_core_erp.sales_incentive.expiry import expire_policies
from a2z_core_erp.a2z_core_erp.sales_incentive.slab import get_rate

MATRIX = "Sample Slabs FY 2026-27"


def _first(doctype, filters=None):
	return frappe.get_all(doctype, filters=filters or {}, pluck="name", limit=1)[0]


class Phase1Base(FrappeTestCase):
	def setUp(self):
		self.company = frappe.db.get_value("Employee", {"status": "Active"}, "company")
		self.employees = frappe.get_all("Employee", filters={"status": "Active", "company": self.company}, pluck="name", limit=3)
		self.customer = frappe.get_all("Customer", filters={"custom_entity": self.company}, pluck="name", limit=1)
		self.customer = self.customer[0] if self.customer else _first("Customer")
		frappe.db.set_value("Customer", self.customer, "custom_entity", self.company)
		self.group = "External Referral"
		self.supplier = self._referrer()

	def tearDown(self):
		frappe.db.rollback()

	def _referrer(self):
		existing = frappe.db.get_value("Supplier", {"supplier_name": "Test Referrer Phase1"})
		if existing:
			return existing
		if True:
			return frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": "Test Referrer Phase1",
					"supplier_group": self.group,
					"custom_entity": self.company,
					"pan": "ABCDE1234F",
					"tax_withholding_category": "TDS - 194H - Individual",
				}
			).insert(ignore_permissions=True).name

	def policy(self, **kw):
		d = {
			"doctype": "Sales Incentive Policy",
			"entity": self.company,
			"client_site": self.customer,
			"referred_by": "Internal",
			"applied_management_fee": 8,
			"effective_from": today(),
			"commission_team": [
				{"member_type": "Internal", "employee": self.employees[0], "assigned_as": "Technical", "allocation_percent": 60},
				{"member_type": "Internal", "employee": self.employees[1], "assigned_as": "HR", "allocation_percent": 40},
			],
		}
		d.update(kw)
		return frappe.get_doc(d)


class TestSlabs(Phase1Base):
	def test_matrix_rates_follow_slabs(self):  # A01 (reads the live matrix, which users may edit)
		slabs = frappe.get_all("Incentive Slab", filters={"parent": MATRIX}, fields=["fee_from", "fee_to", "internal_rate", "external_rate"], order_by="fee_from")
		self.assertTrue(slabs)
		for slab in slabs:
			self.assertEqual(get_rate(MATRIX, slab.fee_from, "Internal"), slab.internal_rate)
			self.assertEqual(get_rate(MATRIX, slab.fee_from, "External"), slab.external_rate)
		self.assertEqual(get_rate(MATRIX, 1000, "External"), slabs[-1].external_rate)
		self.assertIsNone(get_rate(MATRIX, 4.9, "Internal"))

	def _matrix(self, slabs, name="T Matrix"):
		return frappe.get_doc({"doctype": "Incentive Slab Matrix", "matrix_name": name, "effective_from": today(), "slabs": slabs})

	def test_first_slab_must_start_at_five(self):
		m = self._matrix([{"fee_from": 3, "fee_to": 6, "internal_rate": 1, "external_rate": 1}])
		self.assertRaises(frappe.ValidationError, m.insert)

	def test_overlap_and_gap_blocked(self):
		s = lambda a, b: {"fee_from": a, "fee_to": b, "internal_rate": 1, "external_rate": 1}
		self.assertRaises(frappe.ValidationError, self._matrix([s(5, 8), s(7, 10)]).insert)
		self.assertRaises(frappe.ValidationError, self._matrix([s(5, 8), s(9, 10)], "T2").insert)
		self._matrix([s(5, 8), s(8, None)], "T3").insert()


class TestPolicy(Phase1Base):
	def test_internal_policy_rate_from_slab(self):  # A03
		p = self.policy().insert()
		self.assertEqual(p.net_commission_rate, get_rate(MATRIX, 8, "Internal"))
		self.assertEqual(p.status, "Draft")
		self.assertFalse(p.is_exception)

	def test_external_policy_rate_and_rules(self):  # A04
		team = [
			{"member_type": "External", "supplier": self.supplier, "assigned_as": "External Referrer", "allocation_percent": 100},
		]
		p = self.policy(referred_by="External", commission_team=team, effective_to=add_days(today(), 30)).insert()
		self.assertEqual(p.net_commission_rate, get_rate(MATRIX, 8, "External"))
		# internal member not allowed unless eligible
		team2 = team[:1] + [{"member_type": "Internal", "employee": self.employees[0], "assigned_as": "Technical", "allocation_percent": 0}]
		self.assertRaises(frappe.ValidationError, self.policy(referred_by="External", commission_team=team2).insert)
		team2[0]["allocation_percent"] = 70
		team2[1]["allocation_percent"] = 30
		self.policy(referred_by="External", internal_team_eligible=1, commission_team=team2, client_site=self.customer,
			effective_from=add_days(today(), 400)).insert()

	def test_internal_policy_rejects_external_member(self):
		team = [{"member_type": "External", "supplier": self.supplier, "assigned_as": "External Referrer", "allocation_percent": 100}]
		self.assertRaises(frappe.ValidationError, self.policy(commission_team=team).insert)

	def test_allocation_must_total_100(self):  # A05
		p = self.policy()
		p.commission_team[1].allocation_percent = 30
		self.assertRaises(frappe.ValidationError, p.insert)

	def test_inactive_row_excluded_from_total(self):  # A06
		p = self.policy()
		p.commission_team[1].active = 0
		p.commission_team[0].allocation_percent = 100
		p.insert()

	def test_row_dates_default_to_policy_start(self):
		p = self.policy().insert()
		self.assertEqual(str(p.commission_team[0].effective_from), str(p.effective_from))

	def test_overlap_blocked(self):  # A07
		self.policy().insert()
		self.assertRaises(frappe.ValidationError, self.policy().insert)
		self.assertRaises(frappe.ValidationError, self.policy(effective_from=add_days(today(), 10)).insert)

	def test_non_overlapping_period_allowed(self):
		self.policy(effective_to=add_days(today(), 30)).insert()
		self.policy(effective_from=add_days(today(), 31)).insert()

	def test_fee_below_five_is_exception(self):  # A09
		p = self.policy(applied_management_fee=4)
		self.assertRaises(frappe.ValidationError, p.insert)  # rate required
		p = self.policy(applied_management_fee=4, net_commission_rate=0.25).insert()
		self.assertTrue(p.is_exception)
		self.assertEqual(p.net_commission_rate, 0.25)

	def test_exception_needs_note_to_activate(self):
		from frappe.model.workflow import apply_workflow

		p = self.policy(applied_management_fee=4, net_commission_rate=0.25).insert()
		self.assertRaises(frappe.ValidationError, apply_workflow, p, "Activate")  # exception: not direct
		p = apply_workflow(p, "Send for Approval")
		self.assertEqual(p.status, "Pending Approval")
		self.assertRaises(frappe.ValidationError, apply_workflow, p, "Approve")  # no note
		p = frappe.get_doc("Sales Incentive Policy", p.name)
		p.exception_approval_note = "Approved by CIC"
		p.save()
		p = apply_workflow(p, "Approve")
		self.assertEqual(p.status, "Active")

	def test_approval_note_saved_before_approve(self):
		from frappe.model.workflow import apply_workflow

		from a2z_core_erp.a2z_core_erp.sales_incentive.policy import save_approval_note

		p = self.policy(applied_management_fee=4, net_commission_rate=0.25).insert()
		self.assertRaises(frappe.ValidationError, save_approval_note, p.name, "x")  # not pending yet
		p = apply_workflow(p, "Send for Approval")
		self.assertRaises(frappe.ValidationError, save_approval_note, p.name, "  ")
		save_approval_note(p.name, "CIC approved")
		p = apply_workflow(frappe.get_doc("Sales Incentive Policy", p.name).as_dict(), "Approve")  # stale client doc
		self.assertEqual(p.status, "Active")
		self.assertEqual(p.exception_approval_note, "CIC approved")

	def test_normal_policy_activates_directly(self):
		from frappe.model.workflow import apply_workflow

		p = apply_workflow(self.policy().insert(), "Activate")
		self.assertEqual(p.status, "Active")
		p = apply_workflow(p, "Close")
		self.assertEqual(p.status, "Closed")

	def test_policy_expires_by_daily_job(self):  # A08
		p = self.policy(effective_from=add_days(today(), -30), effective_to=add_days(today(), -1)).insert()
		p.db_set("status", "Active")
		expire_policies()
		self.assertEqual(frappe.db.get_value("Sales Incentive Policy", p.name, "status"), "Expired")

	def test_row_added_after_active_needs_note(self):  # A11
		p = self.policy().insert()
		p.db_set("status", "Active")
		p.reload()
		p.commission_team[0].allocation_percent = 40
		p.commission_team[1].allocation_percent = 30
		p.append("commission_team", {"member_type": "Internal", "employee": self.employees[2], "assigned_as": "BD Team Lead", "allocation_percent": 30})
		self.assertRaises(frappe.ValidationError, p.save)
		p.reload()
		p.commission_team[0].allocation_percent = 40
		p.commission_team[1].allocation_percent = 30
		p.append("commission_team", {"member_type": "Internal", "employee": self.employees[2], "assigned_as": "BD Team Lead", "allocation_percent": 30})
		p.commission_team[2].approval_note = "Re-joined, approved by management"
		p.save()

	def test_employee_exit_deactivates_rows(self):  # A10
		from a2z_core_erp.a2z_core_erp.sales_incentive.employee_exit import deactivate_rows

		p = self.policy().insert()
		deactivate_rows(self.employees[0], add_days(today(), 5))
		p.reload()
		row = p.commission_team[0]
		self.assertEqual(row.active, 0)
		self.assertEqual(str(row.effective_to), add_days(today(), 5))
		self.assertEqual(p.commission_team[1].active, 1)


class TestReferrerSupplier(Phase1Base):
	def test_pan_and_tds_required(self):  # A02
		s = frappe.get_doc({"doctype": "Supplier", "supplier_name": "No Pan Ref", "supplier_group": self.group, "custom_entity": self.company})
		self.assertRaises(frappe.ValidationError, s.insert)
		s.pan = "ABCDE1234F"
		self.assertRaises(frappe.ValidationError, s.insert)
		s.tax_withholding_category = "TDS - 194H - Individual"
		s.insert()

	def test_non_referral_supplier_member_blocked(self):
		other = frappe.get_all("Supplier", filters={"supplier_group": ("!=", self.group)}, pluck="name", limit=1)[0]
		team = [{"member_type": "External", "supplier": other, "assigned_as": "External Referrer", "allocation_percent": 100}]
		self.assertRaises(frappe.ValidationError, self.policy(referred_by="External", commission_team=team).insert)
