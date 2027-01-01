"""Bitsol: close permission gaps that customised permissions cause on version 16.

Customised permissions (Custom DocPerm, set in Role Permissions Manager) replace a doctype's
standard permissions completely. On Bitsol sites two kinds of gap appear after the move to
version 16, which checks field permissions on filters and moved Interview Round into
Interview Type:

1. Level gaps: Project, Item and Supplier have fields at permlevel 1 but their customised
   permissions have no level-1 rule, so no role (not even Administrator) can read those fields:
   - Project: `users`, `copied_from`
   - Item and Supplier: `restrict_to_companies`, `allowed_companies`
   For each level that has fields but no customised read rule, the standard rows of that level
   are copied in (Project: Desk User, Projects Manager; Item: Item Manager; Supplier: Purchase
   Master Manager). A level that already has a customised rule is left alone.

2. Interview Type: version 16 merged Interview Round into Interview Type (see
   bitsol_merge_interview_round_into_interview_type). Roles the site allowed on Interview Round
   but not on Interview Type (on Bitsol: Interviewer) would lose access to that data, so their
   Interview Round rules are copied to Interview Type.

Expense Claim is handled by bitsol_expense_claim_level1_custom_perms. Running this again does
nothing.
"""

import frappe

LEVEL_GAP_DOCTYPES = ("Project", "Item", "Supplier")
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
	for doctype in LEVEL_GAP_DOCTYPES:
		fill_level_gaps(doctype)
	carry_interview_round_roles()


def fill_level_gaps(doctype):
	if not frappe.db.exists("DocType", doctype):
		return

	custom = frappe.get_all("Custom DocPerm", filters={"parent": doctype}, fields=["permlevel", "read"])
	if not custom:
		return

	readable_levels = {row.permlevel for row in custom if row.read}
	field_levels = {df.permlevel for df in frappe.get_meta(doctype).fields if df.permlevel}
	missing = sorted(field_levels - readable_levels)
	if not missing:
		return

	standard = frappe.get_all(
		"DocPerm",
		filters={"parent": doctype, "parenttype": "DocType", "permlevel": ("in", missing)},
		fields=["role", "permlevel", *PERM_FLAGS],
	)
	for row in standard:
		add_custom_perm(doctype, row, row.permlevel)

	frappe.clear_cache(doctype=doctype)


def carry_interview_round_roles():
	target = "Interview Type"
	if not frappe.db.exists("DocType", target):
		return

	custom = frappe.get_all("Custom DocPerm", filters={"parent": target}, fields=["role", "permlevel"])
	if not custom:
		return  # standard permissions apply, and they already include Interviewer

	existing = {(row.role, row.permlevel) for row in custom}
	round_rows = frappe.get_all(
		"Custom DocPerm",
		filters={"parent": "Interview Round", "permlevel": 0},
		fields=["role", "permlevel", *PERM_FLAGS],
	)
	added = False
	for row in round_rows:
		if (row.role, 0) in existing:
			continue
		add_custom_perm(target, row, 0)
		added = True

	if added:
		frappe.clear_cache(doctype=target)


def add_custom_perm(doctype, source, permlevel):
	if not frappe.db.exists("Role", source.role):
		return
	if frappe.db.exists("Custom DocPerm", {"parent": doctype, "role": source.role, "permlevel": permlevel}):
		return

	perm = frappe.new_doc("Custom DocPerm")
	perm.update(
		{
			"parent": doctype,
			"parenttype": "DocType",
			"parentfield": "permissions",
			"role": source.role,
			"permlevel": permlevel,
			**{flag: source.get(flag) or 0 for flag in PERM_FLAGS},
		}
	)
	perm.insert(ignore_permissions=True)
