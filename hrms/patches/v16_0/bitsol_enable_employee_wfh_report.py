"""Bitsol: re-enable the Employee Work From Homes report.

It was disabled on sites when it had no code (its query lived in a database copy). The report
now has a real implementation, but report sync keeps a site's `disabled` value, so turn it on
here. Its number cards and chart depend on it.
"""

import frappe


def execute():
	if frappe.db.get_value("Report", "Employee Work From Homes", "disabled"):
		frappe.db.set_value("Report", "Employee Work From Homes", "disabled", 0)
