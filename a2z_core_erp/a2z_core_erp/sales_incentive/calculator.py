"""Pure incentive maths (no database): realisation shares, member split and rounding.

Earned = Adjusted Base x Rate x Realisation Ratio (UC-B06..B08). The functions here take
plain numbers so each use case can be tested with the worked examples of the design.
"""

from frappe.utils import flt

REASON_NOT_ACTIVE = "Not Active"
REASON_OUTSIDE_DATES = "Outside Dates"
REASON_EXITED = "Employee Exited"
REASON_INTERNAL_NOT_ELIGIBLE = "Internal Not Eligible"


def realisation_shares(received_amounts, denominator):
	"""Share of the pool earned by each receipt, oldest first, never above 100% in total.

	received_amounts: money received per receipt (0 for receipts that are not realised).
	denominator: invoice Grand Total minus Credit Note Grand Total.
	"""
	denominator = flt(denominator)
	shares, used = [], 0.0
	for received in received_amounts:
		share = flt(received) / denominator if denominator > 0 else 0.0
		share = max(min(share, 1.0 - used), 0.0)
		shares.append(share)
		used += share
	return shares


def receipt_earning(adjusted_base, rate_percent, share):
	"""Incentive earned on one receipt, rounded to 2 decimals."""
	return flt(flt(adjusted_base) * flt(rate_percent) / 100 * flt(share), 2)


def split_among_members(earning, members):
	"""Split an earning by allocation %, among eligible members only.

	members: list of dicts with `allocation_percent` and `reason` (None when eligible).
	Returns a list of amounts in the same order. Members that cannot earn get 0 and their
	share is not given to anyone else. Each amount is rounded to 2 decimals and the
	last eligible member takes the paise left over.
	"""
	eligible = [i for i, m in enumerate(members) if not m.get("reason")]
	amounts = [0.0] * len(members)
	if not eligible:
		return amounts
	eligible_percent = sum(flt(members[i]["allocation_percent"]) for i in eligible)
	distributable = flt(earning * eligible_percent / 100, 2)
	given = 0.0
	for i in eligible[:-1]:
		amounts[i] = flt(earning * flt(members[i]["allocation_percent"]) / 100, 2)
		given += amounts[i]
	amounts[eligible[-1]] = flt(distributable - given, 2)
	return amounts


def member_reason(member, on_date, exited_on=None, left=False, internal_allowed=True):
	"""Why a member cannot earn on a receipt dated `on_date`, or None if they can (UC-B04).

	exited_on: relieving date of an internal member; left: employee status is Left.
	"""
	if member.get("member_type") == "Internal" and not internal_allowed:
		return REASON_INTERNAL_NOT_ELIGIBLE
	if member.get("member_type") == "Internal" and left and (not exited_on or on_date > exited_on):
		return REASON_EXITED
	if not member.get("active"):
		return REASON_NOT_ACTIVE
	start, end = member.get("effective_from"), member.get("effective_to")
	if (start and on_date < start) or (end and on_date > end):
		return REASON_OUTSIDE_DATES
	return None
