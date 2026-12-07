import frappe
from frappe.tests.utils import FrappeTestCase

from a2z_core_erp.a2z_core_erp.sales_incentive import realisation
from a2z_core_erp.a2z_core_erp.sales_incentive.settings import is_incentive_enabled
from a2z_core_erp.a2z_core_erp.sales_incentive.snapshot import freeze_policy_on_invoice

ENTRY, LEDGER = "Incentive Realisation Entry", "Incentive Ledger"


def switch(on):
	frappe.db.set_single_value("General Settings", "si_enabled", 1 if on else 0)


class TestSwitch(FrappeTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_switch_reads_the_setting(self):
		switch(True)
		self.assertTrue(is_incentive_enabled())
		switch(False)
		self.assertFalse(is_incentive_enabled())

	def draft_invoice(self):
		name = frappe.db.get_value("Sales Invoice", {"docstatus": 1, "is_return": 0, "incentive_policy": ("is", "set")}, "name")
		if not name:
			self.skipTest("No invoice with a policy on this site")
		src = frappe.get_doc("Sales Invoice", name)
		doc = frappe.copy_doc(src)
		doc.posting_date = src.posting_date
		return doc

	def test_new_invoice_gets_a_policy_only_while_enabled(self):
		switch(True)
		doc = self.draft_invoice()
		freeze_policy_on_invoice(doc)
		self.assertTrue(doc.incentive_policy)
		self.assertTrue(doc.get("incentive_team"))
		switch(False)
		freeze_policy_on_invoice(doc)
		self.assertFalse(doc.incentive_policy)
		self.assertFalse(doc.get("incentive_team"))

	def single_receipt(self):
		for e in frappe.get_all(ENTRY, filters={"status": "Realised", "source_voucher_type": "Payment Entry"}, fields=["name", "source_voucher", "sales_invoice"]):
			if frappe.db.count(ENTRY, {"source_voucher": e.source_voucher}) == 1:
				return e
		self.skipTest("No single-invoice Payment Entry with an entry on this site")

	def forget(self, entry):
		"""Make the receipt look new: remove its entry and ledger rows (inside the rolled-back test)."""
		frappe.db.delete(LEDGER, {"realisation_entry": entry.name})
		frappe.db.delete(ENTRY, {"name": entry.name})

	def test_entry_is_made_even_while_disabled(self):
		e = self.single_receipt()
		self.forget(e)
		switch(False)
		self.assertIn(("Payment Entry", e.source_voucher), realisation.pending_vouchers())
		realisation.sync_voucher("Payment Entry", e.source_voucher)
		self.assertEqual(frappe.db.count(ENTRY, {"source_voucher": e.source_voucher}), 1)

	def test_existing_entry_still_follows_its_voucher_while_disabled(self):
		e = self.single_receipt()
		switch(False)
		frappe.db.set_value("Payment Entry", e.source_voucher, "docstatus", 2)  # as if cancelled
		realisation.sync_voucher("Payment Entry", e.source_voucher)
		self.assertEqual(frappe.db.get_value(ENTRY, e.name, "status"), "Reversed")
