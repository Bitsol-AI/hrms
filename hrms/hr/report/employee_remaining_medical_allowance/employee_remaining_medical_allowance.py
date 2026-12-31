# Copyright (c) 2026, Bitsol Technologies and contributors
# For license information, please see license.txt

import frappe
from frappe import _
from frappe.query_builder.functions import Coalesce, Date, Sum
from frappe.utils import flt, get_year_ending, get_year_start, getdate


def execute(filters: dict | None = None) -> tuple[list[dict], list[dict]]:
	from_date, to_date = get_period(frappe._dict(filters or {}))
	return get_columns(), get_data(from_date, to_date)


def get_period(filters: frappe._dict) -> tuple:
	"""Return the requested dates. A missing date is taken from the other one's year, or from the current year."""
	from_date = getdate(filters.from_date) if filters.from_date else None
	to_date = getdate(filters.to_date) if filters.to_date else None

	from_date = from_date or getdate(get_year_start(to_date or getdate()))
	to_date = to_date or getdate(get_year_ending(from_date))

	if from_date > to_date:
		frappe.throw(_("From Date cannot be greater than To Date"))

	return from_date, to_date


def get_columns() -> list[dict]:
	# The mobile app reads these fieldnames. `name` must stay a Link to Employee: Frappe uses it
	# to limit the rows to the employees the user is permitted to see.
	return [
		{
			"label": _("Employee"),
			"fieldname": "name",
			"fieldtype": "Link",
			"options": "Employee",
			"width": 200,
		},
		{
			"label": _("Medical Allowance"),
			"fieldname": "medical_allowance",
			"fieldtype": "Currency",
			"width": 160,
		},
		{
			"label": _("Medical Availed"),
			"fieldname": "medical_availed",
			"fieldtype": "Currency",
			"width": 160,
		},
		{
			"label": _("Medical Balance"),
			"fieldname": "medical_balance",
			"fieldtype": "Currency",
			"width": 160,
		},
	]


def get_data(from_date, to_date) -> list[dict]:
	availed = get_availed_amounts(from_date, to_date)
	employees = frappe.get_all("Employee", fields=["name", "medical_allowance"], order_by="name")

	for employee in employees:
		# Past allowances are not stored, so every period uses the employee's present allowance
		employee.medical_allowance = flt(employee.medical_allowance)
		employee.medical_availed = flt(availed.get(employee.name), 2)
		# rounded because the app prints the number as it is
		employee.medical_balance = flt(employee.medical_allowance - employee.medical_availed, 2)

	return employees


def get_availed_amounts(from_date, to_date) -> dict[str, float]:
	"""Return the total of approved Medical claims dated within the period, per employee."""
	claim = frappe.qb.DocType("Reimbursement")

	# Claims from before `status` and `reimbursement_date` were added have no date and still say Open.
	# Submitting was the approval then, so a submitted one counts, on the day it was created.
	is_old_claim = claim.reimbursement_date.isnull() & (claim.status == "Open")
	claim_date = Coalesce(claim.reimbursement_date, Date(claim.creation))

	return dict(
		frappe.qb.from_(claim)
		.select(claim.employee, Sum(claim.total_amount))
		.where(
			(claim.docstatus == 1)
			& (claim.reimbursement_type == "Medical")
			& ((claim.status == "Approved") | is_old_claim)
			& (claim_date >= from_date)
			& (claim_date <= to_date)
		)
		.groupby(claim.employee)
		.run()
	)
