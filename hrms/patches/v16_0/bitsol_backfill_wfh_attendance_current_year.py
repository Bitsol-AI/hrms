"""Bitsol: mark Work From Home attendance for requests approved before that feature existed.

Approved Work From Home requests now create "Work From Home" attendance on approval (see
hrms.hr.doctype.work_from_home.work_from_home). Requests approved earlier have none. This patch
backfills the current calendar year only: for every approved, submitted request that overlaps
the year, it marks the days of that request that fall inside the year, with the same rules as
approval (holidays skipped unless Include Holidays, approved leave skipped, half-day date marked
Half Day, existing attendance for the day updated to Work From Home with a comment).

Earlier years are left as they are. Running it again changes nothing, because days that already
have the right attendance are skipped. A request that cannot be processed (for example an
employee who has left) is recorded in the Error Log and the others continue.
"""

import datetime

import frappe
from frappe.utils import getdate


def execute():
	today = getdate()
	year_start = datetime.date(today.year, 1, 1)
	year_end = datetime.date(today.year, 12, 31)

	names = frappe.get_all(
		"Work From Home",
		filters={
			"docstatus": 1,
			"status": "Approved",
			"from_date": ("<=", year_end),
			"to_date": (">=", year_start),
		},
		pluck="name",
		order_by="from_date",
	)
	if not names:
		return

	mute = frappe.flags.mute_messages
	frappe.flags.mute_messages = True
	try:
		for name in names:
			backfill(name, year_start, year_end)
	finally:
		frappe.flags.mute_messages = mute


def backfill(name, year_start, year_end):
	doc = frappe.get_doc("Work From Home", name)
	# only the part of the request inside the current year; the document itself is not saved
	doc.from_date = max(getdate(doc.from_date), year_start)
	doc.to_date = min(getdate(doc.to_date), year_end)
	if not doc.get("company"):
		doc.company = frappe.db.get_value("Employee", doc.employee, "company")

	savepoint = f"wfh_backfill_{frappe.scrub(name)}"
	frappe.db.savepoint(savepoint)
	try:
		doc.create_attendance_records()
	except Exception:
		frappe.db.rollback(save_point=savepoint)
		frappe.log_error(title=f"Work From Home attendance backfill failed for {name}")
