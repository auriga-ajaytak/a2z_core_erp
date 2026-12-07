import frappe
from frappe.tests.utils import FrappeTestCase

INCENTIVE_ROLES = ("Incentive Admin", "Incentive Senior Management", "Incentive Finance", "Incentive Approver")
DOCTYPES = ("Sales Incentive Policy", "Incentive Slab Matrix", "Incentive Realisation Entry", "Incentive Ledger", "Incentive Payout Batch")
REPORTS = ("Invoice Realisation Trace", "Sales Incentive Register", "Pending Realisation", "Member-wise Incentive Summary", "Lapsed Incentive", "Incentive Exception Queue")


def make_user(email, roles):
	user = frappe.get_doc({"doctype": "User", "email": email, "first_name": "Uat", "send_welcome_email": 0, "enabled": 1}).insert(ignore_permissions=True)
	user.add_roles(*roles)
	return user


class TestPermissions(FrappeTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def roles_of(self, doctype, level=0):
		return {p.role for p in frappe.get_meta(doctype).permissions if p.permlevel == level and p.read}

	def test_every_incentive_role_can_read_every_incentive_document(self):
		for doctype in DOCTYPES:
			missing = set(INCENTIVE_ROLES) - self.roles_of(doctype)
			self.assertFalse(missing, f"{doctype}: {missing} cannot read it")

	def test_only_finance_edits_ledger_side_and_only_approver_approves(self):
		batch = {p.role: p for p in frappe.get_meta("Incentive Payout Batch").permissions}
		self.assertTrue(batch["Incentive Finance"].write and batch["Incentive Finance"].create)
		self.assertTrue(batch["Incentive Approver"].submit)
		for doctype in ("Incentive Ledger", "Incentive Realisation Entry"):
			for p in frappe.get_meta(doctype).permissions:
				self.assertFalse(p.write or p.create or p.delete, f"{doctype}: {p.role} must be read-only")

	def test_sales_invoice_incentive_fields_sit_on_level_two_with_a_reader_list(self):
		fields = [f for f in frappe.get_meta("Sales Invoice").fields if f.fieldname.startswith("incentive_")]
		self.assertTrue(fields)
		self.assertEqual({f.permlevel for f in fields}, {2})
		readers = {p.role for p in frappe.get_meta("Sales Invoice").permissions if p.permlevel == 2 and p.read}
		self.assertTrue(set(INCENTIVE_ROLES) <= readers)
		self.assertNotIn("Accounts User", readers)
		self.assertNotIn("All", readers)

	def sample_invoice(self):
		name = frappe.db.get_value("Sales Invoice", {"docstatus": 1, "incentive_policy": ("is", "set")}, "name")
		if not name:
			self.skipTest("No invoice with a policy on this site")
		return name

	def test_accounts_user_does_not_see_incentive_fields_but_finance_does(self):
		name = self.sample_invoice()
		make_user("uat.accounts@example.com", ["Accounts User"])
		make_user("uat.finance@example.com", ["Accounts User", "Incentive Finance"])
		frappe.set_user("uat.accounts@example.com")
		doc = frappe.get_doc("Sales Invoice", name)
		doc.apply_fieldlevel_read_permissions()
		self.assertFalse(doc.get("incentive_policy"))
		self.assertFalse(doc.get("incentive_team"))
		frappe.set_user("uat.finance@example.com")
		doc = frappe.get_doc("Sales Invoice", name)
		doc.apply_fieldlevel_read_permissions()
		self.assertTrue(doc.get("incentive_policy"))

	def test_reports_are_limited_to_the_agreed_roles(self):
		expected = {"Accounts Manager", "System Manager", *INCENTIVE_ROLES}
		for name in REPORTS:
			roles = {r.role for r in frappe.get_doc("Report", name).roles}
			self.assertEqual(roles, expected, name)

	def test_workspace_lists_every_doctype_and_report_and_all_links_resolve(self):
		ws = frappe.get_doc("Workspace", "Sales Incentive")
		targets = {(l.link_type, l.link_to) for l in ws.links if l.type == "Link"}
		for doctype in DOCTYPES:
			self.assertIn(("DocType", doctype), targets)
		for report in REPORTS:
			self.assertIn(("Report", report), targets)
		for kind, name in targets:
			self.assertTrue(frappe.db.exists(kind, name), f"workspace links to missing {kind} {name}")
