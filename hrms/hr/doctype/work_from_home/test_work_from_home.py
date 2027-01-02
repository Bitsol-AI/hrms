# Copyright (c) 2023, Frappe Technologies Pvt. Ltd. and Contributors
# See license.txt

import frappe
from frappe.tests.utils import FrappeTestCase

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.doctype.work_from_home.work_from_home import get_number_of_wfh_days

FRIDAY, SATURDAY, SUNDAY, MONDAY = "2027-01-15", "2027-01-16", "2027-01-17", "2027-01-18"


class TestWorkFromHome(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.holiday_list = frappe.get_doc(
			{
				"doctype": "Holiday List",
				"holiday_list_name": "_Test WFH Weekends",
				"from_date": "2027-01-01",
				"to_date": "2027-12-31",
				"holidays": [
					{"holiday_date": SATURDAY, "description": "Saturday"},
					{"holiday_date": SUNDAY, "description": "Sunday"},
				],
			}
		).insert()
		self.employee = make_employee("test_wfh_days@example.com", company="_Test Company")
		frappe.db.set_value("Employee", self.employee, "holiday_list", self.holiday_list.name)
		frappe.clear_document_cache("Employee", self.employee)

	def tearDown(self):
		frappe.db.rollback()
		frappe.clear_document_cache("Employee", self.employee)

	def make_wfh(self, from_date, to_date, **args):
		return frappe.get_doc(
			{
				"doctype": "Work From Home",
				"employee": self.employee,
				"from_date": from_date,
				"to_date": to_date,
				"status": "Requested",
				**args,
			}
		)

	def test_total_sent_by_client_is_replaced(self):
		wfh = self.make_wfh(FRIDAY, MONDAY, total_days=4).insert()
		self.assertEqual(wfh.total_days, 2)
		self.assertEqual(frappe.db.get_value("Work From Home", wfh.name, "total_days"), 2)
		self.assertEqual(get_number_of_wfh_days(self.employee, FRIDAY, MONDAY), 2)

	def test_old_total_is_corrected_on_approval(self):
		wfh = self.make_wfh(FRIDAY, MONDAY).insert()
		wfh.db_set("total_days", 4)
		wfh.reload()
		wfh.status = "Approved"
		wfh.submit()
		self.assertEqual(wfh.total_days, 2)

	def test_half_day(self):
		wfh = self.make_wfh(MONDAY, MONDAY, half_day=1, total_days=0.5).insert()
		self.assertEqual(wfh.total_days, 0.5)

		wfh = self.make_wfh("2027-01-20", "2027-01-21", half_day=1, half_day_date="2027-01-21").insert()
		self.assertEqual(wfh.total_days, 1.5)

	def test_request_with_only_holidays(self):
		self.assertRaises(frappe.ValidationError, self.make_wfh(SATURDAY, SUNDAY, total_days=2).insert)
		half_day = self.make_wfh(SATURDAY, SATURDAY, half_day=1, total_days=0.5)
		self.assertRaises(frappe.ValidationError, half_day.insert)

	def test_old_request_with_wrong_dates_can_be_rejected(self):
		# only holidays, and To Date before From Date
		for from_date, to_date in ((SATURDAY, SATURDAY), (MONDAY, FRIDAY)):
			with self.subTest(from_date=from_date, to_date=to_date):
				wfh = self.make_wfh("2027-01-25", "2027-01-25").insert()
				wfh.db_set({"from_date": from_date, "to_date": to_date})
				wfh.reload()
				wfh.status = "Rejected"
				wfh.reason_for_rejection = "Wrong dates"
				wfh.submit()
				self.assertEqual(wfh.docstatus, 1)
				self.assertEqual(wfh.total_days, 0)

	def test_to_date_before_from_date(self):
		self.assertRaises(frappe.ValidationError, self.make_wfh(MONDAY, FRIDAY).insert)
		self.assertEqual(get_number_of_wfh_days(self.employee, MONDAY, FRIDAY), 0)
