# Copyright (c) 2023, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt
import datetime

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import (
	add_days,
	cint,
	date_diff,
	flt,
	format_date,
	get_first_day,
	get_last_day,
	get_link_to_form,
	getdate,
	today,
)

from erpnext.setup.doctype.employee.employee import is_holiday

from hrms.hr.utils import validate_active_employee, validate_date_range_length, validate_dates
from hrms.utils.holiday_list import get_holiday_dates_between, get_holiday_dates_between_range

WFH_MONTHLY_LIMIT = 5
WFH_ATTENDANCE_STATUS = "Work From Home"


@frappe.whitelist()
def get_number_of_wfh_days(
	employee: str,
	from_date: datetime.date | str,
	to_date: datetime.date | str,
	half_day: int | str | None = None,
	half_day_date: datetime.date | str | None = None,
	holiday_list: str | None = None,
	include_holidays: int | str | None = None,
) -> float:
	"""Returns number of work from home days between 2 dates after considering half day and holidays.

	With `include_holidays`, holidays count as WFH days too (attendance is marked on them).
	"""
	number_of_days = 0
	if cint(half_day) == 1:
		if getdate(from_date) == getdate(to_date):
			number_of_days = 0.5
		elif half_day_date and getdate(from_date) <= getdate(half_day_date) <= getdate(to_date):
			number_of_days = date_diff(to_date, from_date) + 0.5
		else:
			number_of_days = date_diff(to_date, from_date) + 1
	else:
		number_of_days = date_diff(to_date, from_date) + 1

	if not cint(include_holidays):
		number_of_days = flt(number_of_days) - flt(get_wfh_holidays(employee, from_date, to_date, holiday_list))
	if number_of_days == 0:
		frappe.throw(_("The day(s) on which you are applying for work from home are holidays."))
	return number_of_days


def get_wfh_holidays(
	employee: str,
	from_date: datetime.date | str,
	to_date: datetime.date | str,
	holiday_list: str | None = None,
) -> int:
	"""Number of holidays for the employee between two dates.

	v15 used `leave_application.get_holidays(employee, from_date, to_date, holiday_list=...)`.
	In v16 that function lost the `holiday_list` argument and gained a leave-access check, so the
	holidays are read from `hrms.utils.holiday_list` directly (which also honours Holiday List
	Assignments changing inside the range).
	"""
	if holiday_list:
		holidays = get_holiday_dates_between(holiday_list, from_date, to_date)
	else:
		holidays = get_holiday_dates_between_range(employee, from_date, to_date)
	return len(set(holidays))


class WorkFromHome(Document):
	def validate(self):
		validate_active_employee(self.employee)
		validate_dates(self, self.from_date, self.to_date, False)
		validate_date_range_length(self.from_date, self.to_date)
		self.validate_half_day()
		self.validate_same_day_wfh()
		self.validate_attendance_request_overlap()
		self.validate_leave_on_same_day()
		self.half_day_wfh_scenarios()

	def validate_half_day(self):
		if not self.half_day:
			self.half_day_date = None
			return
		if not self.half_day_date and getdate(self.from_date) == getdate(self.to_date):
			self.half_day_date = self.from_date
		if not self.half_day_date:
			frappe.throw(
				_("{0} is required for a half day request").format(
					frappe.bold(_(self.meta.get_label("half_day_date")))
				),
				frappe.MandatoryError,
			)
		if not getdate(self.from_date) <= getdate(self.half_day_date) <= getdate(self.to_date):
			frappe.throw(_("Half day date should be in between from date and to date"))

	def validate_attendance_request_overlap(self):
		"""A Work From Home request and an Attendance Request must not mark the same days."""
		overlapping = frappe.db.get_value(
			"Attendance Request",
			{
				"employee": self.employee,
				"docstatus": ("<", 2),
				"from_date": ("<=", self.to_date),
				"to_date": (">=", self.from_date),
			},
			"name",
		)
		if overlapping:
			frappe.throw(
				_("Employee {0} already has an Attendance Request {1} that overlaps with this period").format(
					frappe.bold(self.employee), get_link_to_form("Attendance Request", overlapping)
				),
				title=_("Overlapping Attendance Request"),
			)

	def validate_same_day_wfh(self):
		"""Validate if a WFH already exists for the same employee on the same date."""

		# Check if there is any overlapping WFH request for the same employee
		existing_wfh = frappe.db.exists(
			"Work From Home",
			{
				"employee": self.employee,
				"from_date": ["<=", self.to_date],
				"to_date": [">=", self.from_date],
				"docstatus": ["!=", 2],  # Exclude cancelled records
				"name": ["!=", self.name],  # Exclude the current WFH record
			},
		)

		if existing_wfh:
			frappe.throw(
				_("A Work From Home entry already exists for this employee on the selected date(s).")
			)

	def validate_leave_on_same_day(self):
		conflicting_leaves = frappe.db.sql(
			"""
								SELECT name FROM `tabLeave Application`
								WHERE employee = %s AND docstatus = 1
								AND ((from_date >= %s AND to_date <= %s)
								OR (from_date = %s AND half_day = 1))
							""",
			(self.employee, self.from_date, self.to_date, self.from_date),
		)
		if conflicting_leaves:
			frappe.throw(_("Cannot apply for WFH as there is an existing leave on the same date."))

	def half_day_wfh_scenarios(self):
		if not self.half_day:
			conflicting_leaves = frappe.db.sql(
				"""
						SELECT name FROM `tabLeave Application`
						WHERE employee = %s AND docstatus = 1
						AND ((from_date <= %s AND to_date >= %s)
						OR (from_date = %s AND half_day = 1))
					""",
				(self.employee, self.from_date, self.to_date, self.from_date),
			)
			if conflicting_leaves:
				frappe.throw(
					_(
						"Cannot apply for full-day WFH as there is an existing full-day leave on the same date."
					)
				)

	def before_save(self):
		if self.status == "Approved" and self.wfh_limit_reached():
			frappe.msgprint(
				"Warning: This user has reached or exceeded the 5 days WFH limit for this month",
				indicator="orange",
				title="WFH Limit Reached",
			)

	def wfh_limit_reached(self):
		total_wfh_days = 0
		if self.employee and self.from_date and self.to_date:
			first_day_of_month = get_first_day(self.from_date)
			last_day_of_month = get_last_day(self.from_date)
			total_wfh_days = frappe.db.sql(
				"""
					SELECT COALESCE(SUM(total_days), 0) FROM `tabWork From Home`
					WHERE employee = %s AND from_date BETWEEN %s AND %s
					AND docstatus = 1
				""",
				(self.employee, first_day_of_month, last_day_of_month),
			)
			total_wfh_days = total_wfh_days[0][0] if total_wfh_days else 0
		return flt(total_wfh_days) + flt(self.total_days) > WFH_MONTHLY_LIMIT

	def before_submit(self):
		if self.status != "Approved" and self.status != "Rejected":
			frappe.throw(_("Only document with status 'Approved' or 'Rejected' can be submitable."))
		if self.status == "Approved":
			self.validate_attendance_to_create()

	def on_submit(self):
		if self.status == "Approved":
			self.create_attendance_records()

	def on_cancel(self):
		for name in frappe.get_all(
			"Attendance",
			{"employee": self.employee, "work_from_home": self.name, "docstatus": 1},
			pluck="name",
		):
			frappe.get_doc("Attendance", name).cancel()

	# Attendance: an approved request marks "Work From Home" attendance for each day, like an
	# Attendance Request with reason "Work From Home" does in standard hrms.

	def validate_attendance_to_create(self):
		warnings = self.get_attendance_warnings()
		request_days = date_diff(self.to_date, self.from_date) + 1
		if len(warnings) == request_days and not any(w["action"] == "Overwrite" for w in warnings):
			table = [[_("Date"), _("Reason"), _("Action")]]
			table += [[format_date(w["date"]), _(w["reason"]), _(w["action"])] for w in warnings]
			frappe.msgprint(
				title=_("No attendance records to create due to following reasons"),
				msg=table,
				as_table=True,
				raise_exception=True,
			)

	def create_attendance_records(self):
		for day in range(date_diff(self.to_date, self.from_date) + 1):
			attendance_date = add_days(self.from_date, day)
			if self.should_mark_attendance(attendance_date):
				self.create_or_update_attendance(attendance_date)

	def create_or_update_attendance(self, date):
		doc = self.get_attendance_doc(date)
		status = self.get_attendance_status(date)

		if not doc:
			doc = frappe.new_doc("Attendance")
			doc.update(
				{
					"employee": self.employee,
					"attendance_date": date,
					"shift": self.shift,
					"company": self.company or frappe.db.get_value("Employee", self.employee, "company"),
					"work_from_home": self.name,
					"status": status,
					"half_day_status": "Absent" if status == "Half Day" else None,
				}
			)
			doc.insert(ignore_permissions=True)
			doc.submit()
			return

		shift = {"shift": self.shift} if self.shift and not doc.shift else {}
		old_status = doc.status
		if old_status != status:
			# db_set skips validate, so refresh Bitsol's expected working hours for the new status too
			doc.status = status
			if hasattr(doc, "set_expected_working_hours"):
				doc.set_expected_working_hours()
			updates = {"status": status, "work_from_home": self.name, **shift}
			if doc.meta.has_field("expected_working_hours"):
				updates["expected_working_hours"] = doc.expected_working_hours
			if status == "Half Day":
				updates["half_day_status"] = "Absent"
			doc.db_set(updates)
			doc.add_comment(
				comment_type="Info",
				text=_("Changed the status from {0} to {1} via Work From Home {2}").format(
					frappe.bold(old_status), frappe.bold(status), self.name
				),
			)
			frappe.msgprint(
				_("Updated status from {0} to {1} for date {2} in the attendance record {3}").format(
					frappe.bold(old_status),
					frappe.bold(status),
					frappe.bold(format_date(date)),
					get_link_to_form("Attendance", doc.name),
				),
				title=_("Attendance Updated"),
			)
		elif status == "Half Day" and doc.half_day_status == "Absent":
			doc.db_set({"half_day_status": "Present", "work_from_home": self.name, **shift})
			doc.add_comment(
				comment_type="Info",
				text=_("Changed the Status for Other Half from {0} to {1} via Work From Home {2}").format(
					frappe.bold("Absent"), frappe.bold("Present"), self.name
				),
			)

	def should_mark_attendance(self, attendance_date):
		if not self.include_holidays and is_holiday(self.employee, attendance_date):
			frappe.msgprint(
				_("Attendance not submitted for {0} as it is a Holiday.").format(
					frappe.bold(format_date(attendance_date))
				)
			)
			return False
		if self.has_leave_record(attendance_date):
			frappe.msgprint(
				_("Attendance not submitted for {0} as {1} is on leave.").format(
					frappe.bold(format_date(attendance_date)), frappe.bold(self.employee)
				)
			)
			return False
		return True

	def has_leave_record(self, attendance_date):
		leaves = frappe.get_all(
			"Leave Application",
			filters={
				"employee": self.employee,
				"docstatus": 1,
				"status": "Approved",
				"from_date": ("<=", attendance_date),
				"to_date": (">=", attendance_date),
			},
			fields=["name", "half_day", "half_day_date"],
		)
		if self.half_day and self.half_day_date and getdate(self.half_day_date) == getdate(attendance_date):
			half_day_leaves = [
				leave
				for leave in leaves
				if leave.half_day
				and leave.half_day_date
				and getdate(leave.half_day_date) == getdate(attendance_date)
			]
			# one half-day leave on this date leaves the other half for the WFH request to mark
			if len(half_day_leaves) == 1:
				leaves.remove(half_day_leaves[0])
		return leaves[0].name if leaves else None

	def get_attendance_doc(self, attendance_date):
		# attendance without a shift counts as a duplicate for any shift, so it is updated instead
		shift_filters = [["shift", "is", "not set"]]
		if self.shift:
			shift_filters.append(["shift", "=", self.shift])
		name = frappe.get_all(
			"Attendance",
			filters={"employee": self.employee, "attendance_date": attendance_date, "docstatus": ("!=", 2)},
			or_filters=shift_filters,
			pluck="name",
			limit=1,
		)
		return frappe.get_doc("Attendance", name[0]) if name else None

	def get_attendance_status(self, attendance_date):
		if self.half_day and self.half_day_date and getdate(self.half_day_date) == getdate(attendance_date):
			return "Half Day"
		return WFH_ATTENDANCE_STATUS

	def status_unchanged(self, attendance_date):
		new_status = self.get_attendance_status(attendance_date)
		doc = self.get_attendance_doc(attendance_date)
		if doc and doc.status == new_status:
			return not (new_status == "Half Day" and self.half_day and doc.half_day_status == "Absent")
		return False

	@frappe.whitelist()
	def get_attendance_warnings(self) -> list:
		"""Days that will be skipped or whose existing attendance will be overwritten on approval."""
		validate_date_range_length(self.from_date, self.to_date)
		warnings = []
		for day in range(date_diff(self.to_date, self.from_date) + 1):
			attendance_date = add_days(self.from_date, day)
			if not self.include_holidays and is_holiday(self.employee, attendance_date):
				warnings.append({"date": attendance_date, "reason": "Holiday", "action": "Skip"})
			elif self.has_leave_record(attendance_date):
				warnings.append({"date": attendance_date, "reason": "On Leave", "action": "Skip"})
			elif self.status_unchanged(attendance_date):
				warnings.append(
					{"date": attendance_date, "reason": "Attendance status unchanged", "action": "Skip"}
				)
			else:
				doc = self.get_attendance_doc(attendance_date)
				if doc:
					warnings.append(
						{
							"date": attendance_date,
							"reason": "Attendance already marked",
							"record": doc.name,
							"action": "Overwrite",
						}
					)
		return warnings

	def after_insert(self):
		try:
			if self.status == "Requested":
				parent_doc = frappe.get_doc("Work From Home", self.name)
				args = parent_doc.as_dict()
				email_template = frappe.get_doc("Email Template", "WFH Request Template")
				message_res = frappe.render_template(email_template.response, args)
				sender_email = frappe.get_doc("User", frappe.session.user).email
				try:
					frappe.sendmail(
						recipients=self.approver_id,
						cc=self.team_lead_id,
						sender=sender_email,
						subject=email_template.subject,
						message=message_res,
						reference_doctype=self.doctype,
						reference_name=self.name,
					)
					frappe.msgprint(
						"Email sent to HR <b>"
						+ (self.approver_id or "")
						+ "</b> and the lead <b>"
						+ (self.team_lead_id or "")
						+ "</b>"
					)
				except frappe.OutgoingEmailError:
					pass
		except Exception as e:
			frappe.msgprint("Something went wrong! \n %s" % (str(e)))


@frappe.whitelist()
def send_wfh_feedback_forms() -> None:
	from frappe.utils.logger import set_log_level

	set_log_level("DEBUG")
	logger = frappe.logger("wfh_feedback", allow_site=True, file_count=10)
	sender = get_sender_email()
	yesterday = add_days(today(), -1)
	employees_wfh = frappe.db.sql(
		"""
			SELECT DISTINCT
				e.name AS employee_id,
				e.employee_name,
				e.team_lead,
				e.team_lead_name
			FROM `tabEmployee` e
			JOIN `tabWork From Home` wfh ON wfh.employee = e.name
			WHERE wfh.status = 'Approved'
			AND %(yesterday)s BETWEEN wfh.from_date AND wfh.to_date
		""",
		{"yesterday": yesterday},
		as_dict=True,
	)

	if not employees_wfh:
		return
	for employee in employees_wfh:
		email_template = frappe.get_doc("Email Template", "WFH Feedback Email")
		message_res = frappe.render_template(email_template.response, employee)
		frappe.sendmail(
			sender=sender, recipients=employee.team_lead, subject=email_template.subject, message=message_res
		)
		logger.info(
			f"Email has been sent to Team Lead: {employee.team_lead_name} for Employee: {employee.employee_name}"
		)


def get_sender_email() -> str | None:
	return frappe.db.get_single_value("HR Settings", "sender_email")
