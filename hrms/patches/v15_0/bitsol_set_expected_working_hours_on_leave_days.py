"""Bitsol: correct expected_working_hours of attendance created or updated by leave approval.

Leave approval used to skip Attendance.validate, so these records kept the field's default of
8 hours, or the hours of the status they had before. The field is read-only and always follows
the status, so every record linked to a leave application is brought in line with it.
"""

import frappe

from hrms.hr.doctype.attendance.attendance import get_expected_working_hours


def execute():
	if not frappe.db.has_column("Attendance", "expected_working_hours"):
		return

	Attendance = frappe.qb.DocType("Attendance")
	for status in ("On Leave", "Half Day"):
		hours = get_expected_working_hours(status)
		(
			frappe.qb.update(Attendance)
			.set(Attendance.expected_working_hours, hours)
			.where(
				(Attendance.status == status)
				& (Attendance.leave_application.isnotnull())
				& (Attendance.leave_application != "")
				& (
					(Attendance.expected_working_hours != hours) | Attendance.expected_working_hours.isnull()
				)
			)
		).run()
