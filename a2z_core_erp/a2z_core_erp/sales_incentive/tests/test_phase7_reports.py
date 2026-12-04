import importlib
import unittest

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import flt

from a2z_core_erp.a2z_core_erp.sales_incentive import report_utils as ru

R = "a2z_core_erp.a2z_core_erp.report."


def report(folder):
	return importlib.import_module(f"{R}{folder}.{folder}")


class TestPureReports(unittest.TestCase):
	def test_g03_default_bracket_edges(self):
		b = list(ru.DEFAULT_BRACKETS)
		self.assertEqual([ru.bracket_for(d, b) for d in (0, 30, 31, 60, 61, 90, 91, 400)], ["0-30", "0-30", "31-60", "31-60", "61-90", "61-90", "90+", "90+"])

	def test_g03_custom_bracket_gap_gives_none(self):
		self.assertIsNone(ru.bracket_for(20, [("0-10", 0, 10), ("30+", 30, None)]))

	def test_g03_sum_by_bracket(self):
		self.assertEqual(ru.sum_by_bracket([(5, 100), (45, 50), (200, 25)], list(ru.DEFAULT_BRACKETS)), {"0-30": 100, "31-60": 50, "61-90": 0, "90+": 25})

	def test_g03_pending_incentive_is_rate_on_unpaid_share(self):
		pending = report("pending_realisation").pending_incentive
		self.assertEqual(pending(100000, 118000, 59000, 3), 1500.0)  # half unpaid, 3% of 100,000
		self.assertEqual(pending(100000, 118000, 0, 3), 0.0)
		self.assertEqual(pending(100000, 0, 5000, 3), 0.0)

	def test_g05_lapsed_incentive(self):
		lapsed = report("lapsed_incentive").lapsed_incentive
		self.assertEqual(lapsed(100000, 118000, 3, 11800), 300.0)
		self.assertEqual(lapsed(100000, 118000, 3, 0), 0.0)

	def test_g04_member_summary_buckets(self):
		rows = [
			{"member_type": "Internal", "employee": "E1", "member_name": "E", "amount": 100, "status": "Earned"},
			{"member_type": "Internal", "employee": "E1", "member_name": "E", "amount": 200, "status": "Paid"},
			{"member_type": "Internal", "employee": "E1", "member_name": "E", "amount": -50, "status": "Clawback Pending"},
			{"member_type": "Internal", "employee": "E1", "member_name": "E", "amount": 70, "status": "Excluded"},
		]
		m = report("member_wise_incentive_summary").summarise(rows)[0]
		self.assertEqual((m["open"], m["paid"], m["pending"], m["excluded"], m["net"]), (100, 200, -50, 70, 250))


class TestReportsOnData(FrappeTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def run_report(self, folder, **filters):
		cols, data = report(folder).execute(filters)
		fields = {c["fieldname"] for c in cols}
		for row in data:
			self.assertLessEqual(set(row) - {"name"}, fields | {"name"}, f"{folder}: row has keys with no column")
		return cols, data

	def test_g07_all_reports_run_and_dynamic_links_have_their_type_column(self):
		for folder in ("invoice_realisation_trace", "sales_incentive_register", "pending_realisation", "member_wise_incentive_summary", "lapsed_incentive", "incentive_exception_queue"):
			cols, _data = self.run_report(folder)
			names = {c["fieldname"] for c in cols}
			for c in cols:
				if c["fieldtype"] == "Dynamic Link":
					self.assertIn(c["options"], names, f"{folder}: {c['fieldname']} points at a missing type column")

	def test_g02_register_total_equals_ledger(self):
		_c, data = self.run_report("sales_incentive_register")
		rows = [r for r in data if r.get("name")]
		if not rows:
			self.skipTest("No ledger rows on this site")
		self.assertEqual(flt(data[-1]["amount"], 2), flt(sum(r["amount"] for r in rows), 2))
		self.assertEqual(len(rows), frappe.db.count("Incentive Ledger"))

	def test_g02_register_filters(self):
		status = frappe.db.get_value("Incentive Ledger", {}, "status")
		if not status:
			self.skipTest("No ledger rows on this site")
		_c, data = self.run_report("sales_incentive_register", status=status)
		self.assertTrue(all(r["status"] == status for r in data if r.get("name")))

	def test_g04_member_summary_net_equals_ledger_without_excluded(self):
		_c, data = self.run_report("member_wise_incentive_summary")
		if not data:
			self.skipTest("No ledger rows on this site")
		expected = frappe.db.sql("select ifnull(sum(amount),0) from `tabIncentive Ledger` where status not in ('Excluded','Reversed','Not Eligible')")[0][0]
		self.assertEqual(flt(data[-1]["net"], 2), flt(expected, 2))

	def test_g01_trace_has_a_row_per_receipt_and_shows_invoice_once(self):
		invoice = frappe.db.get_value("Incentive Realisation Entry", {"status": "Realised"}, "sales_invoice")
		if not invoice:
			self.skipTest("No realisation entries on this site")
		_c, data = self.run_report("invoice_realisation_trace", sales_invoice=invoice)
		self.assertEqual(len(data), frappe.db.count("Incentive Realisation Entry", {"sales_invoice": invoice}))
		self.assertEqual(sum(1 for r in data if r.get("grand_total")), 1)

	def test_g03_pending_brackets_add_up_and_custom_style_needs_brackets(self):
		cols, data = self.run_report("pending_realisation")
		if data:
			total = data[-1]
			self.assertEqual(flt(sum(total[k] for k in total if k.startswith("b_")), 2), flt(total["pending"], 2))
		gs = frappe.get_doc("General Settings")
		if not gs.get("si_custom_ageing_brackets"):
			with self.assertRaises(frappe.ValidationError):
				report("pending_realisation").execute({"ageing_style": "Custom"})

	def test_g06_exception_queue_lists_exceptions_with_reason(self):
		entry = frappe.db.get_value("Incentive Realisation Entry", {"status": "Realised"}, "name")
		if not entry:
			self.skipTest("No realisation entries on this site")
		frappe.db.set_value("Incentive Realisation Entry", entry, {"status": "Exception", "exception_reason": "Test reason"})
		_c, data = self.run_report("incentive_exception_queue")
		row = next(r for r in data if r["name"] == entry)
		self.assertEqual((row["status"], row["exception_reason"]), ("Exception", "Test reason"))

	def test_g05_lapsed_lists_entries_with_deductions(self):
		parent = frappe.db.get_value("Incentive Realisation Deduction", {"amount_lost": (">", 0)}, "parent")
		if not parent:
			self.skipTest("No deduction on this site")
		_c, data = self.run_report("lapsed_incentive")
		self.assertIn(parent, [r.get("entry") for r in data])

	def test_g07_reports_are_closed_to_users_without_an_incentive_role(self):
		frappe.set_user("Guest")
		for folder in ("invoice_realisation_trace", "sales_incentive_register", "pending_realisation", "member_wise_incentive_summary", "lapsed_incentive", "incentive_exception_queue"):
			with self.assertRaises(frappe.PermissionError):
				report(folder).execute({})

	def test_g07_sales_invoice_connections_include_incentive_records(self):
		from a2z_core_erp.a2z_core_erp.sales_incentive.dashboards import sales_invoice_dashboard
		data = sales_invoice_dashboard({"transactions": []})
		self.assertEqual(data["non_standard_fieldnames"]["Incentive Ledger"], "sales_invoice")
		self.assertIn("Incentive Realisation Entry", data["transactions"][-1]["items"])
