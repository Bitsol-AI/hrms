"""Bitsol: delete the duplicate Work From Home reports and the card built on one of them.

"Employee Work From Homes" is now a working standard report (see
bitsol_enable_employee_wfh_report). These earlier copies are no longer needed:
- report "Employee Work From Homes-2" (a database-only script copy)
- report "Employee work from home-2" (an empty standard stub)
- number card "Total Work from homes" (reads "Employee Work From Homes-2")

The card is first removed from any dashboard or workspace that shows it.
"""

import frappe

REPORTS = ("Employee Work From Homes-2", "Employee work from home-2")
CARD = "Total Work from homes"


def execute():
	if frappe.db.exists("Number Card", CARD):
		frappe.db.delete("Number Card Link", {"card": CARD})
		frappe.db.delete("Workspace Number Card", {"number_card_name": CARD})
		frappe.delete_doc("Number Card", CARD, force=True, ignore_permissions=True)

	for report in REPORTS:
		if not frappe.db.exists("Report", report):
			continue
		for child, field in (("Workspace Link", "link_to"), ("Workspace Shortcut", "link_to")):
			frappe.db.delete(child, {field: report})
		frappe.db.delete("Custom Role", {"report": report})
		frappe.db.delete("Prepared Report", {"report_name": report})
		frappe.delete_doc("Report", report, force=True, ignore_permissions=True)

	frappe.clear_cache()
