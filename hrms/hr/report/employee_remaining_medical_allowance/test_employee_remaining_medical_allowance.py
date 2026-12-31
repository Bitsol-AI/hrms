# Copyright (c) 2026, Bitsol Technologies and contributors
# See license.txt

import frappe
from frappe.desk.query_report import run
from frappe.tests.utils import FrappeTestCase
from frappe.utils import getdate

from erpnext.setup.doctype.employee.test_employee import make_employee

from hrms.hr.report.employee_remaining_medical_allowance.employee_remaining_medical_allowance import (
	execute,
	get_period,
)

REPORT = "Employee Remaining Medical Allowance"
YEAR_2024 = {"from_date": "2024-01-01", "to_date": "2024-12-31"}
YEAR_2025 = {"from_date": "2025-01-01", "to_date": "2025-12-31"}


class TestEmployeeRemainingMedicalAllowance(FrappeTestCase):
	def setUp(self):
		self.employee = make_employee("medical_report@example.com", company="_Test Company")
		self.other_employee = make_employee("medical_report_other@example.com", company="_Test Company")
		for employee in (self.employee, self.other_employee):
			frappe.db.set_value(
				"Employee",
				employee,
				# stored figures the report must not use for a period
				{"medical_allowance": 50000, "medical_availed": 777, "medical_balance": 49223},
			)

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()

	def make_claim(self, amount, date, **values):
		"""Insert the claim as stored, so that old records can be set up too"""
		claim = frappe.get_doc(
			{
				"doctype": "Reimbursement",
				"employee": self.employee,
				"reimbursement_type": "Medical",
				"reimbursement_date": date,
				"status": "Approved",
				"docstatus": 1,
				"total_amount": amount,
				**values,
			}
		)
		claim.name = frappe.generate_hash(length=12)
		claim.db_insert()
		return claim

	def get_row(self, filters=None, employee=None):
		_columns, data = execute(filters)
		return next(row for row in data if row.name == (employee or self.employee))

	def assert_amounts(self, row, availed, balance, allowance=50000):
		self.assertEqual(
			(row["medical_allowance"], row["medical_availed"], row["medical_balance"]),
			(allowance, availed, balance),
		)

	def test_each_year_has_its_own_claims(self):
		self.make_claim(1000, "2024-01-01")
		self.make_claim(2000, "2024-12-31")
		self.make_claim(4000, "2025-01-01")
		self.make_claim(8000, "2025-12-31")

		self.assert_amounts(self.get_row(YEAR_2024), 3000, 47000)
		self.assert_amounts(self.get_row(YEAR_2025), 12000, 38000)
		self.assert_amounts(self.get_row(YEAR_2025, self.other_employee), 0, 50000)

	def test_only_approved_submitted_medical_claims_count(self):
		self.make_claim(1000, "2025-03-01")
		self.make_claim(2000, "2025-03-01", status="Rejected")
		self.make_claim(4000, "2025-03-01", status="Open")
		self.make_claim(8000, "2025-03-01", docstatus=0)
		self.make_claim(16000, "2025-03-01", docstatus=2)
		self.make_claim(32000, "2025-03-01", reimbursement_type="Meal")

		self.assert_amounts(self.get_row(YEAR_2025), 1000, 49000)

	def test_old_claims_without_status_and_date(self):
		# the last moment of the year must still count for that year
		self.make_claim(1000, None, status="Open", creation="2024-12-31 23:30:00")
		self.make_claim(2000, None, status="Open", creation="2024-05-01 10:00:00", docstatus=0)
		self.make_claim(4000, None, status="Open", creation="2024-05-01 10:00:00", docstatus=2)
		self.make_claim(8000, None, status="Rejected", creation="2024-05-01 10:00:00")

		self.assert_amounts(self.get_row(YEAR_2024), 1000, 49000)
		self.assert_amounts(self.get_row(YEAR_2025), 0, 50000)

	def test_claim_date_decides_the_year_not_creation(self):
		self.make_claim(1000, "2024-12-20", creation="2025-01-05 10:00:00")

		self.assert_amounts(self.get_row(YEAR_2024), 1000, 49000)
		self.assert_amounts(self.get_row(YEAR_2025), 0, 50000)

	def test_amounts_have_no_float_noise(self):
		self.make_claim(45678.35, "2025-03-01")
		self.assert_amounts(self.get_row(YEAR_2025), 45678.35, 4321.65)

	def test_employee_without_allowance(self):
		frappe.db.set_value("Employee", self.employee, "medical_allowance", 0)
		self.assert_amounts(self.get_row(YEAR_2025), 0, 0, allowance=0)

	def test_period_defaults(self):
		year = getdate().year
		current_year = (getdate(f"{year}-01-01"), getdate(f"{year}-12-31"))

		self.assertEqual(get_period(frappe._dict()), current_year)
		self.assertEqual(
			get_period(frappe._dict(from_date="2024-03-01")), (getdate("2024-03-01"), getdate("2024-12-31"))
		)
		self.assertEqual(
			get_period(frappe._dict(to_date="2024-03-01")), (getdate("2024-01-01"), getdate("2024-03-01"))
		)
		self.assertRaises(
			frappe.ValidationError, get_period, frappe._dict(from_date="2025-01-01", to_date="2024-01-01")
		)

	def test_app_request_returns_only_own_row(self):
		"""The mobile app calls the report this way, as the signed-in employee"""
		self.make_claim(1000, "2025-03-01")
		user = frappe.db.get_value("Employee", self.employee, "user_id")
		self.assertTrue(frappe.db.exists("User Permission", {"user": user, "allow": "Employee"}))

		with self.set_user(user):
			result = run(REPORT, filters=YEAR_2025, ignore_prepared_report=1)["result"]

		self.assertEqual([row["name"] for row in result], [self.employee])
		self.assert_amounts(result[0], 1000, 49000)
