# Copyright (c) 2026, Auriga IT and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class IncentiveLedger(Document):
	def on_trash(self):
		frappe.throw(_("Incentive Ledger rows cannot be deleted. Reversals are written as minus rows."))
