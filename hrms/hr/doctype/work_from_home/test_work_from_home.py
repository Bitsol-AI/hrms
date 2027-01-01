# Copyright (c) 2023, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.utils import add_days, getdate

from hrms.hr.doctype.attendance.attendance import mark_attendance
from hrms.hr.doctype.attendance_request.test_attendance_request import create_attendance_request
from hrms.tests.test_utils import add_date_to_holiday_list
from hrms.tests.utils import HRMSTestSuite

HOLIDAY_LIST = "Salary Slip Test Holiday List"


class TestWorkFromHome(HRMSTestSuite):
	"""An approved Work From Home request marks attendance like an Attendance Request does."""

	def setUp(self):
		self.employee = frappe.get_doc("Employee", "_T-Employee-00001")
		frappe.db.delete("Holiday", {"parent": HOLIDAY_LIST})
		self.today = getdate()
		self.yesterday = add_days(self.today, -1)

	def get_attendance(self, wfh: str, docstatus: int | None = 1) -> list[dict]:
		filters = {"work_from_home": wfh}
		if docstatus is not None:
			filters["docstatus"] = docstatus
		return frappe.get_all(
			"Attendance",
			filters,
			["status", "docstatus", "attendance_date", "half_day_status", "expected_working_hours"],
			order_by="attendance_date",
		)

	def test_approved_request_marks_work_from_home_attendance(self):
		wfh = make_wfh(self.employee.name, self.yesterday, self.today)
		records = self.get_attendance(wfh.name)

		self.assertEqual(len(records), 2)
		self.assertEqual({r.status for r in records}, {"Work From Home"})
		self.assertEqual({r.expected_working_hours for r in records}, {8})

		wfh.cancel()
		self.assertEqual(self.get_attendance(wfh.name), [])
		self.assertEqual(len(self.get_attendance(wfh.name, docstatus=2)), 2)

	def test_rejected_request_marks_no_attendance(self):
		wfh = make_wfh(self.employee.name, self.yesterday, self.today, status="Rejected")
		self.assertEqual(self.get_attendance(wfh.name, docstatus=None), [])

	def test_overwrites_existing_attendance(self):
		name = mark_attendance(self.employee.name, self.today, "Absent")
		wfh = make_wfh(self.employee.name, self.today, self.today)

		attendance = frappe.get_doc("Attendance", name)
		self.assertEqual(attendance.status, "Work From Home")
		self.assertEqual(attendance.work_from_home, wfh.name)
		self.assertEqual(attendance.expected_working_hours, 8)

	def test_skips_holidays_unless_included(self):
		add_date_to_holiday_list(self.today, HOLIDAY_LIST)

		wfh = make_wfh(self.employee.name, self.yesterday, self.today)
		records = self.get_attendance(wfh.name)
		self.assertEqual([r.attendance_date for r in records], [self.yesterday])
		wfh.cancel()

		wfh = make_wfh(self.employee.name, self.yesterday, self.today, include_holidays=1)
		self.assertEqual(len(self.get_attendance(wfh.name)), 2)

	def test_half_day_marks_half_day_attendance(self):
		wfh = make_wfh(
			self.employee.name, self.yesterday, self.today, half_day=1, half_day_date=self.today
		)
		records = {r.attendance_date: r for r in self.get_attendance(wfh.name)}

		self.assertEqual(records[self.yesterday].status, "Work From Home")
		self.assertEqual(records[self.today].status, "Half Day")
		self.assertEqual(records[self.today].half_day_status, "Absent")

	def test_half_day_date_must_be_inside_the_request(self):
		wfh = make_wfh(
			self.employee.name,
			self.yesterday,
			self.today,
			half_day=1,
			half_day_date=add_days(self.today, 5),
			submit=False,
		)
		self.assertRaises(frappe.ValidationError, wfh.insert)

	def test_blocks_overlap_with_attendance_request(self):
		create_attendance_request(employee=self.employee.name, from_date=self.today, to_date=self.today)
		wfh = make_wfh(self.employee.name, self.today, self.today, submit=False)
		self.assertRaises(frappe.ValidationError, wfh.insert)

	def test_approval_needs_a_day_to_mark(self):
		mark_attendance(self.employee.name, self.today, "Work From Home")
		wfh = make_wfh(self.employee.name, self.today, self.today, submit=False)
		wfh.insert()
		self.assertTrue(any(w["reason"] == "Attendance status unchanged" for w in wfh.get_attendance_warnings()))
		self.assertRaises(frappe.ValidationError, wfh.submit)


class TestWorkFromHomeBackfill(HRMSTestSuite):
	"""hrms.patches.v16_0.bitsol_backfill_wfh_attendance_current_year"""

	def setUp(self):
		self.employee = frappe.get_doc("Employee", "_T-Employee-00001")
		frappe.db.delete("Holiday", {"parent": HOLIDAY_LIST})

	def approved_without_attendance(self, from_date, to_date):
		"""An approved request as it looked before approval marked attendance."""
		wfh = make_wfh(self.employee.name, from_date, to_date)
		frappe.db.delete("Attendance", {"work_from_home": wfh.name})
		return wfh

	def count(self, wfh):
		return frappe.db.count("Attendance", {"work_from_home": wfh.name, "docstatus": 1})

	def test_backfills_current_year_only(self):
		from hrms.patches.v16_0.bitsol_backfill_wfh_attendance_current_year import execute

		today = getdate()
		this_year = self.approved_without_attendance(
			getdate(f"{today.year}-06-01"), getdate(f"{today.year}-06-02")
		)
		last_year = self.approved_without_attendance(
			getdate(f"{today.year - 1}-03-01"), getdate(f"{today.year - 1}-03-02")
		)

		execute()
		self.assertEqual(self.count(this_year), 2)
		self.assertEqual(self.count(last_year), 0)

		# running it again changes nothing
		execute()
		self.assertEqual(self.count(this_year), 2)

	def test_backfill_clips_request_to_the_year(self):
		from hrms.patches.v16_0.bitsol_backfill_wfh_attendance_current_year import execute

		today = getdate()
		jan_1 = getdate(f"{today.year}-01-01")
		wfh = self.approved_without_attendance(add_days(jan_1, -1), jan_1)

		execute()
		dates = frappe.get_all("Attendance", {"work_from_home": wfh.name}, pluck="attendance_date")
		self.assertEqual(dates, [jan_1])


def make_wfh(employee, from_date, to_date, status="Approved", submit=True, **kwargs):
	wfh = frappe.get_doc(
		{
			"doctype": "Work From Home",
			"employee": employee,
			"from_date": from_date,
			"to_date": to_date,
			"status": status,
			"total_days": 1,
			**kwargs,
		}
	)
	if not submit:
		return wfh
	wfh.insert()
	wfh.submit()
	return wfh
