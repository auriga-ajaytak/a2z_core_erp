app_name = "a2z_core_erp"
app_title = "A2Z Core Erp"
app_publisher = "aurigait"
app_description = "a2z core wrp implement"
app_email = "gaurav.agrawal@aurigait.com"
app_license = "mit"

# Apps
# -------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "a2z_core_erp",
# 		"logo": "/assets/a2z_core_erp/logo.png",
# 		"title": "A2Z Core Erp",
# 		"route": "/a2z_core_erp",
# 		"has_permission": "a2z_core_erp.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/a2z_core_erp/css/a2z_core_erp.css"
# app_include_js = "/assets/a2z_core_erp/js/a2z_core_erp.js"

# include js, css files in header of web template
# web_include_css = "/assets/a2z_core_erp/css/a2z_core_erp.css"
# web_include_js = "/assets/a2z_core_erp/js/a2z_core_erp.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "a2z_core_erp/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
doctype_js = {
    "Purchase Order": "public/js/purchase_order.js",
    "Purchase Invoice": "public/js/purchase_invoice.js",
    "Sales Order": "public/js/sales_order.js",
    "Sales Invoice": "public/js/sales_invoice.js",
    "Material Request": "public/js/material_request.js",
    "Address": "public/js/address.js",
    "Payment Entry": "public/js/payment_entry.js",
    "Purchase Receipt": "public/js/purchase_receipt.js",
    "Delivery Note": "public/js/delivery_note.js"
}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "a2z_core_erp/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "a2z_core_erp.utils.jinja_methods",
# 	"filters": "a2z_core_erp.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "a2z_core_erp.install.before_install"
# after_install = "a2z_core_erp.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "a2z_core_erp.uninstall.before_uninstall"
# after_uninstall = "a2z_core_erp.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "a2z_core_erp.utils.before_app_install"
# after_app_install = "a2z_core_erp.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "a2z_core_erp.utils.before_app_uninstall"
# after_app_uninstall = "a2z_core_erp.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "a2z_core_erp.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

override_doctype_class = {
	"Sales Invoice": "a2z_core_erp.a2z_core_erp.overrides.sales_invoice.CustomSalesInvoice",
    "Document Naming Rule": "a2z_core_erp.a2z_core_erp.overrides.document_naming_rule.CustomDocumentNamingRule",
}

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"General Settings": {
		"validate": "a2z_core_erp.a2z_core_erp.sales_incentive.settings.validate_settings",
		"on_update": "a2z_core_erp.a2z_core_erp.sales_incentive.settings.sync_role_holders",
	},
	"Sales Invoice": {
		"validate": "a2z_core_erp.a2z_core_erp.sales_incentive.snapshot.freeze_policy_on_invoice",
		"on_submit": "a2z_core_erp.a2z_core_erp.sales_incentive.realisation.on_credit_note",
		"on_cancel": "a2z_core_erp.a2z_core_erp.sales_incentive.realisation.on_credit_note",
		"before_cancel": "a2z_core_erp.a2z_core_erp.sales_incentive.reversal.block_cancel_if_paid",
	},
	"Journal Entry": {
		"on_submit": "a2z_core_erp.a2z_core_erp.sales_incentive.realisation.on_journal_entry",
		"on_update_after_submit": "a2z_core_erp.a2z_core_erp.sales_incentive.realisation.on_journal_entry",
		"on_cancel": "a2z_core_erp.a2z_core_erp.sales_incentive.realisation.on_journal_entry",
	},
	"Payment Entry": {
		"on_submit": [
			"a2z_core_erp.a2z_core_erp.sales_incentive.realisation.on_payment_entry",
			"a2z_core_erp.a2z_core_erp.sales_incentive.booking.on_payment_for_purchase_invoice",
		],
		"on_update_after_submit": "a2z_core_erp.a2z_core_erp.sales_incentive.realisation.on_payment_entry",
		"on_cancel": [
			"a2z_core_erp.a2z_core_erp.sales_incentive.realisation.on_payment_entry",
			"a2z_core_erp.a2z_core_erp.sales_incentive.booking.on_payment_for_purchase_invoice",
		],
	},
	"Purchase Invoice": {
		"on_submit": "a2z_core_erp.a2z_core_erp.sales_incentive.booking.on_purchase_invoice_submit",
		"on_cancel": ["a2z_core_erp.a2z_core_erp.sales_incentive.booking.on_purchase_invoice_cancel", "a2z_core_erp.a2z_core_erp.sales_incentive.reversal.on_debit_note_cancel"],
		"on_trash": ["a2z_core_erp.a2z_core_erp.sales_incentive.booking.on_purchase_invoice_trash", "a2z_core_erp.a2z_core_erp.sales_incentive.reversal.on_debit_note_cancel"],
	},
	"Additional Salary": {
		"on_submit": "a2z_core_erp.a2z_core_erp.sales_incentive.booking.on_additional_salary_submit",
		"on_cancel": "a2z_core_erp.a2z_core_erp.sales_incentive.booking.on_additional_salary_cancel",
	},
	"Salary Slip": {
		"on_submit": "a2z_core_erp.a2z_core_erp.sales_incentive.booking.on_salary_slip",
		"on_cancel": "a2z_core_erp.a2z_core_erp.sales_incentive.booking.on_salary_slip",
	},
	"Bank Transaction": {
		"on_update": "a2z_core_erp.a2z_core_erp.sales_incentive.realisation.on_bank_transaction",
		"on_update_after_submit": "a2z_core_erp.a2z_core_erp.sales_incentive.realisation.on_bank_transaction",
	},
	"Employee": {
		"on_update": "a2z_core_erp.a2z_core_erp.sales_incentive.employee_exit.on_employee_update",
	},
	"Supplier": {
		"validate": "a2z_core_erp.a2z_core_erp.sales_incentive.supplier.validate_referrer",
	},
}

fixtures = [
	{"dt": "Role", "filters": [["name", "in", ["Incentive Admin", "Incentive Senior Management", "Incentive Finance", "Incentive Approver"]]]},
	{"dt": "Workflow", "filters": [["name", "in", ["Sales Incentive Policy Approval", "Incentive Payout Batch Approval"]]]},
	{"dt": "Workflow State", "filters": [["name", "in", ["Draft", "Pending Approval", "Active", "Expired", "Closed", "Certified", "Approved", "Booked", "Cancelled"]]]},
	{"dt": "Workflow Action Master", "filters": [["name", "in", ["Activate", "Send for Approval", "Approve", "Reject", "Close", "Certify", "Send Back", "Cancel"]]]},
]

# doc_events (template)
# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

scheduler_events = {
	"daily": [
		"a2z_core_erp.a2z_core_erp.sales_incentive.expiry.expire_policies",
		"a2z_core_erp.a2z_core_erp.sales_incentive.realisation.check_pending_realisations",
	],
}

# scheduler_events (template)
# scheduler_events = {
# 	"all": [
# 		"a2z_core_erp.tasks.all"
# 	],
# 	"daily": [
# 		"a2z_core_erp.tasks.daily"
# 	],
# 	"hourly": [
# 		"a2z_core_erp.tasks.hourly"
# 	],
# 	"weekly": [
# 		"a2z_core_erp.tasks.weekly"
# 	],
# 	"monthly": [
# 		"a2z_core_erp.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "a2z_core_erp.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "a2z_core_erp.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
override_doctype_dashboards = {
	"Sales Invoice": "a2z_core_erp.a2z_core_erp.sales_incentive.dashboards.sales_invoice_dashboard",
}

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["a2z_core_erp.utils.before_request"]
# after_request = ["a2z_core_erp.utils.after_request"]

# Job Events
# ----------
# before_job = ["a2z_core_erp.utils.before_job"]
# after_job = ["a2z_core_erp.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"a2z_core_erp.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

