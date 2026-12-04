# Copyright (c) 2026, Auriga IT and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.model.document import Document


class IncentiveRealisationEntry(Document):
	def on_trash(self):
		frappe.throw(_("A Realisation Entry cannot be deleted. It can only be reversed."))
