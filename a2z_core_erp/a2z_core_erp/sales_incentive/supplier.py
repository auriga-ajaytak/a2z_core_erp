"""External referrers are Suppliers in the External Referral group (UC-A02)."""

import frappe
from frappe import _


def validate_referrer(doc, method=None):
	"""PAN and Tax Withholding Category are compulsory for suppliers of a referral group."""
	if not doc.supplier_group:
		return
	if not frappe.db.get_value("Supplier Group", doc.supplier_group, "is_external_referral_group"):
		return
	if not doc.pan:
		frappe.throw(_("PAN is required for a supplier in an External Referral group."))
	if not doc.tax_withholding_category:
		frappe.throw(_("Tax Withholding Category (for example TDS - 194H) is required for a supplier in an External Referral group."))
