# Copyright (c) 2024, Frappe Technologies Pvt. Ltd. and contributors
# For license information, please see license.txt

"""Work From Home days per request (or per employee) in a period.

Used by the "Total WFH" / "Total WFH (This Month)" number cards (sum of `total_days`) and the
"Employees Total Work From Homes" chart (x = `employe_name`, y = `total_days`), so those two
column names must stay as they are.
"""

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate

from hrms.hr.doctype.work_from_home.work_from_home import get_number_of_wfh_days


def execute(filters=None):
	filters = frappe._dict(filters or {})
	rows = get_rows(filters)
	if cint(filters.group_by_employee):
		rows = group_by_employee(rows)
	return get_columns(filters), rows


def get_columns(filters):
	columns = [
		{"fieldname": "employee", "label": _("Employee"), "fieldtype": "Link", "options": "Employee", "width": 140},
		{"fieldname": "employe_name", "label": _("Employee Name"), "fieldtype": "Data", "width": 180},
	]
	if not cint(filters.group_by_employee):
		columns += [
			{"fieldname": "work_from_home", "label": _("Request"), "fieldtype": "Link", "options": "Work From Home", "width": 140},
			{"fieldname": "status", "label": _("Status"), "fieldtype": "Data", "width": 100},
		]
	columns += [
		{"fieldname": "from_date", "label": _("From Date"), "fieldtype": "Date", "width": 110},
		{"fieldname": "to_date", "label": _("To Date"), "fieldtype": "Date", "width": 110},
		{"fieldname": "total_days", "label": _("Total Days"), "fieldtype": "Float", "precision": 1, "width": 100},
	]
	return columns


def get_rows(filters):
	from_date = getdate(filters.from_date) if filters.from_date else None
	to_date = getdate(filters.to_date) if filters.to_date else None
	status = filters.status or "Approved"

	conditions = {"docstatus": ("!=", 2)}
	if status != "All":
		conditions["status"] = status
	if filters.employee:
		conditions["employee"] = filters.employee
	if from_date:
		conditions["to_date"] = (">=", from_date)
	if to_date:
		conditions["from_date"] = ("<=", to_date)

	requests = frappe.get_list(
		"Work From Home",
		filters=conditions,
		fields=[
			"name",
			"employee",
			"employee_name",
			"status",
			"from_date",
			"to_date",
			"half_day",
			"half_day_date",
			"total_days",
			"include_holidays",
		],
		order_by="from_date desc, employee",
	)

	rows = []
	for req in requests:
		start = max(getdate(req.from_date), from_date) if from_date else getdate(req.from_date)
		end = min(getdate(req.to_date), to_date) if to_date else getdate(req.to_date)
		rows.append(
			{
				"employee": req.employee,
				"employe_name": req.employee_name,
				"work_from_home": req.name,
				"status": req.status,
				"from_date": start,
				"to_date": end,
				"total_days": days_in_period(req, start, end),
			}
		)
	return rows


def days_in_period(req, start, end):
	"""WFH days of the request between start and end: half days and holidays counted like the form does."""
	whole_request = start == getdate(req.from_date) and end == getdate(req.to_date)
	if whole_request and req.total_days:
		return flt(req.total_days)

	half_day = cint(req.half_day) and req.half_day_date and start <= getdate(req.half_day_date) <= end
	try:
		return flt(
			get_number_of_wfh_days(
				req.employee,
				start,
				end,
				half_day=1 if half_day else 0,
				half_day_date=req.half_day_date if half_day else None,
				include_holidays=req.include_holidays,
			)
		)
	except frappe.ValidationError:
		return 0.0  # every day in the period is a holiday


def group_by_employee(rows):
	grouped = {}
	for row in rows:
		g = grouped.setdefault(
			row["employee"],
			{
				"employee": row["employee"],
				"employe_name": row["employe_name"],
				"from_date": row["from_date"],
				"to_date": row["to_date"],
				"total_days": 0.0,
			},
		)
		g["from_date"] = min(g["from_date"], row["from_date"])
		g["to_date"] = max(g["to_date"], row["to_date"])
		g["total_days"] += row["total_days"]
	return sorted(grouped.values(), key=lambda r: -r["total_days"])
