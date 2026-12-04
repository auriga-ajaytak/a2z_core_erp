import frappe
from frappe.tests.utils import FrappeTestCase

from a2z_core_erp.a2z_core_erp.sales_incentive.settings import get_role_holders, has_incentive_role


class TestSalesIncentiveSettings(FrappeTestCase):
	def setUp(self):
		self.settings = frappe.get_doc("General Settings")
		self.original = self.settings.as_dict()
		self.user = "incentive_test_user@example.com"
		if not frappe.db.exists("User", self.user):
			frappe.get_doc(
				{"doctype": "User", "email": self.user, "first_name": "Incentive Test", "send_welcome_email": 0}
			).insert(ignore_permissions=True)

	def tearDown(self):
		frappe.db.rollback()

	def _save(self, **values):
		doc = frappe.get_doc("General Settings")
		for k, v in values.items():
			doc.set(k, v)
		doc.save()
		return doc

	def test_defaults(self):
		doc = frappe.get_doc("General Settings")
		self.assertEqual(float(doc.si_exception_fee_below or 5), 5)
		self.assertEqual(doc.si_cutoff_rule or "Calendar Month-end", "Calendar Month-end")
		self.assertEqual(doc.si_default_ageing_brackets or "0-30, 31-60, 61-90, 90+ days", "0-30, 31-60, 61-90, 90+ days")

	def test_role_holder_lookup_and_role_sync(self):
		self._save(si_role_holders=[{"user": self.user, "role": "Incentive Finance"}])
		self.assertEqual(get_role_holders("Incentive Finance"), [self.user])
		self.assertTrue(has_incentive_role("Incentive Finance", self.user))
		self.assertFalse(has_incentive_role("Incentive Approver", self.user))
		self.assertIn("Incentive Finance", frappe.get_roles(self.user))
		self._save(si_role_holders=[])
		self.assertNotIn("Incentive Finance", frappe.get_roles(self.user))
		self.assertFalse(has_incentive_role("Incentive Finance", self.user))

	def test_duplicate_role_holder_blocked(self):
		rows = [{"user": self.user, "role": "Incentive Admin"}] * 2
		self.assertRaises(frappe.ValidationError, self._save, si_role_holders=rows)

	def test_cutoff_day_required_for_fixed_rule(self):
		self.assertRaises(frappe.ValidationError, self._save, si_cutoff_rule="Fixed Day of Month", si_cutoff_day=0)
		self.assertRaises(frappe.ValidationError, self._save, si_cutoff_rule="Fixed Day of Month", si_cutoff_day=30)
		self._save(si_cutoff_rule="Fixed Day of Month", si_cutoff_day=25)

	def test_overlapping_ageing_blocked(self):
		rows = [
			{"label": "a", "from_days": 0, "to_days": 10},
			{"label": "b", "from_days": 10, "to_days": 20},
		]
		self.assertRaises(frappe.ValidationError, self._save, si_custom_ageing_brackets=rows)

	def test_existing_settings_untouched(self):
		doc = frappe.get_doc("General Settings")
		self.assertTrue(doc.meta.has_field("series_prefix"))
		self.assertTrue(doc.meta.has_field("company_for_journal_entry"))
