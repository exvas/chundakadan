"""Who may see an expense document is not the same question as who may approve it."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from chundakadan.chundakadan.api import expense_approval as ea

HR = "hr.viewer@example.com"
STAFF = "plain.staff@example.com"


class TestHrSeesWithoutApproving(FrappeTestCase):
	"""2026-12-05: the HR Manager opened Expense Claim and was told she had
	not created one yet -- there were fifty. HR had been taken out of
	ADMIN_ROLES to stop claims being approved outside the Accounts -> GM
	chain, and that one list also decided who could see every claim."""

	def setUp(self):
		frappe.set_user("Administrator")
		roles = {HR: ["HR Manager", "Employee"], STAFF: ["Employee"]}
		self._roles = patch.object(frappe, "get_roles", side_effect=lambda user=None: roles.get(user, []))
		self._holds = patch.object(
			ea, "_user_holds_role", side_effect=lambda user, role: role in roles.get(user, [])
		)
		self._roles.start()
		self._holds.start()
		self.addCleanup(self._roles.stop)
		self.addCleanup(self._holds.stop)

	def _claim(self, doctype="Expense Claim"):
		return frappe._dict(
			doctype=doctype,
			owner="somebody.else@example.com",
			employee=None,
			current_approver="accounts@example.com",
			approval_flow=[frappe._dict(approver="accounts@example.com", approver_role=ea.ROLE_ACCOUNTS)],
		)

	def test_hr_sees_every_expense_claim_and_advance_in_the_list(self):
		self.assertEqual(ea.get_permission_query_conditions_expense_claim(HR), "")
		self.assertEqual(ea.get_permission_query_conditions_employee_advance(HR), "")

	def test_hr_can_open_one(self):
		for doctype in ("Expense Claim", "Employee Advance"):
			self.assertTrue(ea.has_permission(self._claim(doctype), "read", HR), doctype)

	def test_but_hr_still_cannot_approve(self):
		"""The reason HR left ADMIN_ROLES in the first place."""
		self.assertFalse(ea._user_has_admin_role(HR))
		self.assertFalse(ea._caller_can_act_on(self._claim(), HR))

	def test_seeing_is_read_only(self):
		for ptype in ("write", "submit", "cancel", "delete"):
			self.assertFalse(ea.has_permission(self._claim(), ptype, HR), ptype)

	def test_accounts_documents_stay_as_they_were(self):
		"""Payment Request and Office Expense Voucher are accounts' papers,
		not HR's."""
		self.assertNotEqual(ea.get_permission_query_conditions_payment_request(HR), "")
		self.assertNotEqual(ea.get_permission_query_conditions_office_expense_voucher(HR), "")
		self.assertFalse(ea.has_permission(self._claim("Payment Request"), "read", HR))

	def test_ordinary_staff_still_see_only_their_own(self):
		self.assertNotEqual(ea.get_permission_query_conditions_expense_claim(STAFF), "")
		self.assertFalse(ea.has_permission(self._claim(), "read", STAFF))
