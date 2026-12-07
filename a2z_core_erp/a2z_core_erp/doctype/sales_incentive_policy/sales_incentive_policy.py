# Copyright (c) 2026, Auriga IT and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from a2z_core_erp.a2z_core_erp.sales_incentive import policy, team


class SalesIncentivePolicy(Document):
	def validate(self):
		policy.validate_dates(self)
		policy.validate_client_site(self)
		policy.set_rate_and_exception(self)
		policy.validate_no_overlap(self)
		team.validate_team(self)
		policy.validate_status_rules(self)
