"""Bitsol: give Expense Claim back its level-1 permissions on sites with customised permissions.

Bitsol sites customised Expense Claim in Role Permissions Manager. Customised permissions
(Custom DocPerm) replace the standard DocPerm rows completely, and the Bitsol set only has
permlevel 0 rows, so no role (not even Administrator) can read the only level-1 field,
`approval_status`. Version 15 did not check field permissions on filters; version 16 does,
so everything that filters claims by approval status fails with "You do not have permission
to access field: Expense Claim.approval_status" (the Approved/Rejected Claims number cards,
the Employee Overview claim tiles).

This patch copies the standard level-1 rows of Expense Claim (HR Manager, HR User and
Expense Approver read/write, All read) into the customised permissions. It only runs when
the doctype has customised permissions and none of them is at level 1, so a site whose
administrator already set level-1 rules is left alone. Running it again does nothing.
"""

import frappe

DOCTYPE = "Expense Claim"
PERM_FLAGS = (
	"select",
	"read",
	"write",
	"create",
	"delete",
	"submit",
	"cancel",
	"amend",
	"report",
	"export",
	"import",
	"share",
	"print",
	"email",
	"if_owner",
)


def execute():
	custom = frappe.get_all("Custom DocPerm", filters={"parent": DOCTYPE}, fields=["permlevel"])
	if not custom or any(row.permlevel == 1 for row in custom):
		return

	standard = frappe.get_all(
		"DocPerm",
		filters={"parent": DOCTYPE, "parenttype": "DocType", "permlevel": 1},
		fields=["role", *PERM_FLAGS],
	)

	for row in standard:
		if not frappe.db.exists("Role", row.role):
			continue
		perm = frappe.new_doc("Custom DocPerm")
		perm.update(
			{
				"parent": DOCTYPE,
				"parenttype": "DocType",
				"parentfield": "permissions",
				"role": row.role,
				"permlevel": 1,
				**{flag: row.get(flag) or 0 for flag in PERM_FLAGS},
			}
		)
		perm.insert(ignore_permissions=True)

	frappe.clear_cache(doctype=DOCTYPE)
