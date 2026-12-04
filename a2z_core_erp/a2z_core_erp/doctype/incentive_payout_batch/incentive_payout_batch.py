# Copyright (c) 2026, Auriga IT and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from a2z_core_erp.a2z_core_erp.sales_incentive import payout


class IncentivePayoutBatch(Document):
	def validate(self):
		payout.validate_batch(self)

	def on_update(self):
		payout.sync_after_save(self)

	def on_submit(self):
		payout.finalise_approval(self)

	def on_cancel(self):
		payout.restore_rows(self)

	def on_trash(self):
		payout.release_rows(self)
