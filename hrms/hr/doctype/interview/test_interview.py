import datetime
import os
from unittest.mock import patch

import frappe
from frappe import _
from frappe.core.doctype.user_permission.test_user_permission import create_user
from frappe.custom.doctype.custom_field.custom_field import create_custom_field
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, get_time, getdate, nowtime

from erpnext.setup.doctype.designation.test_designation import create_designation

from hrms.hr.doctype.interview.interview import (
	DuplicateInterviewRoundError,
	get_skill_wise_average_rating,
	update_job_applicant_status,
)
from hrms.hr.doctype.job_applicant.job_applicant import get_interview_details
from hrms.hr.doctype.job_applicant.test_job_applicant import create_job_applicant
from hrms.hr.doctype.job_opening.test_job_opening import get_job_opening
from hrms.tests.test_utils import create_email_template


class TestInterview(FrappeTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		# the reminders read this field, which exists on our sites only as a custom field
		create_custom_field(
			"Employee", {"fieldname": "custom_slack_user_id", "fieldtype": "Data", "label": "Slack User ID"}
		)

	def test_validations_for_designation(self):
		job_applicant = create_job_applicant()
		interview = create_interview_and_dependencies(
			job_applicant.name, designation="_Test_Sales_manager", save=0
		)
		self.assertRaises(DuplicateInterviewRoundError, interview.save)

	# logging the email commits, which would leave this test's records behind for other tests
	@patch("hrms.hr.doctype.interview.interview.log_email_in_comments")
	def test_notification_on_rescheduling(self, _log_email):
		create_email_template("Interview on site")
		job_applicant = create_job_applicant()
		interview = create_interview_and_dependencies(
			job_applicant.name,
			scheduled_on=add_days(getdate(), -4),
			from_time="10:00:00",
			to_time="11:00:00",
		)

		previous_scheduled_date = interview.scheduled_on
		frappe.db.sql("DELETE FROM `tabEmail Queue`")
		# Convert expected value to a `datetime.date` object
		expected_scheduled_date = add_days(
			datetime.datetime.strptime(previous_scheduled_date, "%Y-%m-%d"), 2
		).date()
		interview.reschedule_interview(
			expected_scheduled_date,
			from_time="11:00:00",
			to_time="12:00:00",
		)
		interview.reload()

		self.assertEqual(interview.scheduled_on, expected_scheduled_date)
		self.assertEqual(get_time(interview.from_time), get_time("11:00:00"))
		self.assertEqual(get_time(interview.to_time), get_time("12:00:00"))

		notification = frappe.get_all(
			"Email Queue", filters={"message": ("like", "%Your Interview session is rescheduled from%")}
		)
		self.assertIsNotNone(notification)

	def test_notification_for_scheduling(self):
		from hrms.hr.doctype.interview.interview import send_interview_reminder

		setup_reminder_settings()

		job_applicant = create_job_applicant()
		scheduled_on = (datetime.datetime.now() + datetime.timedelta(minutes=10)).strftime("%Y-%m-%d")

		create_interview_and_dependencies(job_applicant.name, scheduled_on=scheduled_on)

		frappe.db.delete("Email Queue")

		frappe.db.set_single_value("HR Settings", "send_interview_reminder", 0)
		send_interview_reminder()
		self.assertFalse(is_email_queued("Subject: Interview Reminder"))

		frappe.db.set_single_value("HR Settings", "send_interview_reminder", 1)
		send_interview_reminder()
		self.assertTrue(is_email_queued("Subject: Interview Reminder"))

	def test_notification_for_feedback_submission(self):
		from hrms.hr.doctype.interview.interview import send_daily_feedback_reminder

		setup_reminder_settings()

		job_applicant = create_job_applicant()
		scheduled_on = add_days(getdate(), -4)
		create_interview_and_dependencies(
			job_applicant.name, scheduled_on=scheduled_on, status="Under Review"
		)

		# creating the interviewers also queues welcome emails
		frappe.db.delete("Email Queue")

		frappe.db.set_single_value("HR Settings", "send_interview_feedback_reminder", 0)
		send_daily_feedback_reminder()
		self.assertFalse(is_email_queued("Subject: Interview Feedback Reminder"))

		frappe.db.set_single_value("HR Settings", "send_interview_feedback_reminder", 1)
		send_daily_feedback_reminder()
		self.assertTrue(is_email_queued("Subject: Interview Feedback Reminder"))

	def test_get_interview_details_for_applicant_dashboard(self):
		job_applicant = create_job_applicant()
		interview = create_interview_and_dependencies(job_applicant.name)

		interview.reload()
		details = get_interview_details(job_applicant.name)

		self.assertEqual(
			details.get("interviews").get(interview.name),
			{
				"name": interview.name,
				"interview_round": interview.interview_round,
				"scheduled_on": getdate(),
				"average_rating": interview.average_rating,
				"status": "Pending",
			},
		)

	def test_skill_wise_average_rating(self):
		from hrms.hr.doctype.interview_feedback.test_interview_feedback import create_interview_feedback

		job_applicant = create_job_applicant()
		interview = create_interview_and_dependencies(job_applicant.name)

		create_interview_feedback(
			interview.name,
			"test_interviewer1@example.com",
			[{"skill": "Python", "rating": "4"}, {"skill": "JS", "rating": "4"}],
		)
		create_interview_feedback(
			interview.name,
			"test_interviewer2@example.com",
			[{"skill": "Python", "rating": "3"}, {"skill": "JS", "rating": "5"}],
		)

		ratings = get_skill_wise_average_rating(interview.name)
		self.assertEqual(ratings, [{"skill": "Python", "rating": 3.5}, {"skill": "JS", "rating": 4.5}])

	def test_job_applicant_status_update_on_interview_submit(self):
		job_applicant = create_job_applicant()
		job_opening = get_job_opening(
			job_title="_Test Interview Opening",
			company="_Test Company",
			designation=job_applicant.designation,
		)
		job_opening.save()
		job_applicant.db_set("job_title", job_opening.name)
		interview = create_interview_and_dependencies(
			job_applicant.name, scheduled_on=getdate(), status="Cleared"
		)
		interview.submit()
		# have to manually trigger since this is updated via button
		update_job_applicant_status({"job_applicant": interview.job_applicant, "status": "Accepted"})

		# Reload after status update
		job_applicant.reload()
		self.assertEqual(job_applicant.status, "Accepted")

	def tearDown(self):
		frappe.db.rollback()


def create_interview_and_dependencies(
	job_applicant,
	scheduled_on=None,
	from_time=None,
	to_time=None,
	designation=None,
	status=None,
	save=True,
):
	if designation:
		designation = create_designation(designation_name="_Test_Sales_manager").name

	interviewer_1 = create_user("test_interviewer1@example.com", "Interviewer")
	interviewer_2 = create_user("test_interviewer2@example.com", "Interviewer")

	interview_round = create_interview_round(
		"Technical Round",
		["Python", "JS"],
		interviewers=[interviewer_1.name, interviewer_2.name],
		designation=designation,
		save=True,
	)

	interview = frappe.new_doc("Interview")
	interview.interview_round = interview_round.name
	interview.job_applicant = job_applicant
	interview.location = "Onsite"
	# Ensure scheduled_on is always a string
	interview.scheduled_on = getdate(scheduled_on).strftime("%Y-%m-%d")

	interview.from_time = (from_time or nowtime()).split(".")[0]
	interview.to_time = (to_time or nowtime()).split(".")[0]

	interview.append("interview_details", {"interviewer": interviewer_1.name})
	interview.append("interview_details", {"interviewer": interviewer_2.name})

	if status:
		interview.status = status

	if save:
		interview.save()

	return interview


def create_interview_round(name, skill_set, interviewers=None, designation=None, save=True):
	create_skill_set(skill_set)
	interview_round = frappe.new_doc("Interview Round")
	interview_round.round_name = name
	interview_round.interview_type = create_interview_type()
	interview_round.expected_average_rating = "4"
	if designation:
		interview_round.designation = designation

	for skill in skill_set:
		interview_round.append("expected_skill_set", {"skill": skill})

	for interviewer in interviewers or []:
		interview_round.append("interviewers", {"user": interviewer})

	if save:
		interview_round.save()

	return interview_round


def create_skill_set(skill_set):
	for skill in skill_set:
		if not frappe.db.exists("Skill", skill):
			doc = frappe.new_doc("Skill")
			doc.skill_name = skill
			doc.save()


def create_interview_type(name="test_interview_type"):
	if frappe.db.exists("Interview Type", name):
		return frappe.get_doc("Interview Type", name).name
	else:
		doc = frappe.new_doc("Interview Type")
		doc.name = name
		doc.description = "_Test_Description"
		doc.save()

		return doc.name


def is_email_queued(subject):
	return any(subject in message for message in frappe.get_all("Email Queue", pluck="message"))


def setup_reminder_settings():
	create_email_template("Interview Reminder - Candidate", subject="Your Interview")

	if not frappe.db.exists("Email Template", _("Interview Reminder")):
		base_path = frappe.get_app_path("erpnext", "hr", "doctype")
		response = frappe.read_file(
			os.path.join(base_path, "interview/interview_reminder_notification_template.html")
		)

		frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": _("Interview Reminder"),
				"response": response,
				"subject": _("Interview Reminder"),
				"owner": frappe.session.user,
			}
		).insert(ignore_permissions=True)

	if not frappe.db.exists("Email Template", _("Interview Feedback Reminder")):
		base_path = frappe.get_app_path("erpnext", "hr", "doctype")
		response = frappe.read_file(
			os.path.join(base_path, "interview/interview_feedback_reminder_template.html")
		)

		frappe.get_doc(
			{
				"doctype": "Email Template",
				"name": _("Interview Feedback Reminder"),
				"response": response,
				"subject": _("Interview Feedback Reminder"),
				"owner": frappe.session.user,
			}
		).insert(ignore_permissions=True)

	hr_settings = frappe.get_doc("HR Settings")
	hr_settings.interview_reminder_template = _("Interview Reminder")
	hr_settings.feedback_reminder_notification_template = _("Interview Feedback Reminder")
	hr_settings.save()
