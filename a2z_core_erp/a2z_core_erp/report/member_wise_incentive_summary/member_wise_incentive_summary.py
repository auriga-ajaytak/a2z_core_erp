"""Member-wise Incentive Summary (UC-G04): what each employee or referrer has earned, been paid and owes back."""

import frappe

from a2z_core_erp.a2z_core_erp.sales_incentive.report_utils import check_access, col, common_filters

LEDGER = "Incentive Ledger"
OPEN = ("Earned", "In Batch", "Held", "Approved", "Booked")
CLAWBACK = ("Clawback Pending", "Recovered")


def execute(filters=None):
	check_access()
	filters = frappe._dict(filters or {})
	return get_columns(), get_data(filters)


def get_columns():
	return [
		col("Type", "member_type", width=75), col("Employee", "employee", "Link", "Employee", 100), col("Referrer", "supplier", "Link", "Supplier", 110),
		col("Member", "member_name", width=170), col("Earned, Not Yet Paid", "open", "Currency", width=130), col("Paid", "paid", "Currency", width=110),
		col("Clawback Pending", "pending", "Currency", width=120), col("Clawback Recovered", "recovered", "Currency", width=120),
		col("Excluded", "excluded", "Currency", width=100), col("Net Standing", "net", "Currency", width=115),
	]


def summarise(rows):
	"""Pure: group ledger rows (dicts with member keys, amount, status) per member."""
	members = {}
	for r in rows:
		key = (r["member_type"], r.get("employee") or r.get("supplier"))
		m = members.setdefault(key, {"member_type": r["member_type"], "employee": r.get("employee"), "supplier": r.get("supplier"), "member_name": r.get("member_name"),
			"open": 0.0, "paid": 0.0, "pending": 0.0, "recovered": 0.0, "excluded": 0.0})
		amount, status = r["amount"] or 0, r["status"]
		if status in OPEN:
			m["open"] += amount
		elif status == "Paid":
			m["paid"] += amount
		elif status == "Clawback Pending":
			m["pending"] += amount
		elif status == "Recovered":
			m["recovered"] += amount
		elif status == "Excluded":
			m["excluded"] += amount
	out = list(members.values())
	for m in out:
		m["net"] = round(m["open"] + m["paid"] + m["pending"] + m["recovered"], 2)
	return sorted(out, key=lambda m: (m["member_type"], m["member_name"] or ""))


def get_data(filters):
	query = common_filters(filters, "realisation_date", extra=("member_type", "employee", "supplier"))
	rows = frappe.get_all(LEDGER, filters=query, fields=["member_type", "employee", "supplier", "member_name", "amount", "status"])
	data = summarise(rows)
	if data:
		data.append({"member_name": frappe._("Total"), **{k: round(sum(m[k] for m in data), 2) for k in ("open", "paid", "pending", "recovered", "excluded", "net")}})
	return data
