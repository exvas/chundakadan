"""A customer's ledger, and whose customer it is."""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, getdate, today

from chundakadan.chundakadan.api import customer_ledger as cl
from chundakadan.testing import a_company, a_customer, a_stock_item, a_warehouse


class LedgerCase(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.company = a_company()
		self.customer = a_customer(self.company) if self.company else None
		self.item = a_stock_item()
		self.warehouse = a_warehouse(self.company) if self.company else None
		self.receivable = frappe.get_cached_value("Company", self.company, "default_receivable_account")
		self.bank = frappe.db.get_value(
			"Account",
			{"company": self.company, "is_group": 0, "account_type": ["in", ["Bank", "Cash"]]},
			"name",
			order_by="name asc",
		)
		if not (self.company and self.customer and self.item and self.bank):
			self.skipTest("this bench cannot build an invoice and a receipt")
		people = frappe.get_all("Sales Person", filters={"enabled": 1}, pluck="name", order_by="name asc")
		if len(people) < 2:
			self.skipTest("needs two sales persons")
		self.mine, self.theirs = people[0], people[1]
		self._clear_previous()

	def _clear_previous(self):
		"""Submitted vouchers outlive the per-test rollback."""
		for doctype, field, children in (
			("Sales Invoice", "customer", ["Sales Invoice Item"]),
			("Payment Entry", "party", ["Payment Entry Reference"]),
		):
			names = frappe.get_all(doctype, filters={field: self.customer}, pluck="name")
			if not names:
				continue
			frappe.db.delete("GL Entry", {"voucher_type": doctype, "voucher_no": ["in", names]})
			frappe.db.delete("Payment Ledger Entry", {"voucher_type": doctype, "voucher_no": ["in", names]})
			for child in children:
				frappe.db.delete(child, {"parent": ["in", names]})
			frappe.db.delete(doctype, {"name": ["in", names]})
		customer = frappe.get_doc("Customer", self.customer)
		if customer.get("sales_team"):
			customer.set("sales_team", [])
			customer.flags.ignore_mandatory = True
			customer.save(ignore_permissions=True)

	def _invoice(self, amount, days_ago=0, sales_person=None):
		date = add_days(today(), -days_ago)
		doc = frappe.get_doc(
			{
				"doctype": "Sales Invoice",
				"customer": self.customer,
				"company": self.company,
				"currency": frappe.get_cached_value("Company", self.company, "default_currency"),
				"conversion_rate": 1,
				"posting_date": date,
				"set_posting_time": 1,
				"due_date": date,
				"custom_sales_person": sales_person,
				"custom_ignore_overdue_restriction": 1,
				"items": [{"item_code": self.item, "qty": 1, "rate": amount, "warehouse": self.warehouse}],
			}
		)
		doc.flags.ignore_mandatory = True
		doc.insert(ignore_permissions=True)
		doc.submit()
		return doc

	def _receipt(self, amount, days_ago=0, against=()):
		date = add_days(today(), -days_ago)
		doc = frappe.get_doc(
			{
				"doctype": "Payment Entry",
				"payment_type": "Receive",
				"company": self.company,
				"posting_date": date,
				"party_type": "Customer",
				"party": self.customer,
				"paid_from": self.receivable,
				"paid_to": self.bank,
				"paid_amount": amount,
				"received_amount": amount,
				"source_exchange_rate": 1,
				"target_exchange_rate": 1,
				"reference_no": frappe.generate_hash(length=6),
				"reference_date": date,
			}
		)
		for invoice, allocated in against:
			doc.append(
				"references",
				{
					"reference_doctype": "Sales Invoice",
					"reference_name": invoice,
					"allocated_amount": allocated,
				},
			)
		doc.flags.ignore_mandatory = True
		doc.insert(ignore_permissions=True)
		doc.submit()
		return doc

	def _ledger(self, **kwargs):
		return cl.ledger(self.customer, self.company, **kwargs)

	def _gl_balance(self):
		return flt(
			frappe.db.sql(
				"""select sum(debit) - sum(credit) from `tabGL Entry`
				   where party_type = 'Customer' and party = %s and company = %s and is_cancelled = 0""",
				(self.customer, self.company),
			)[0][0]
		)


class TestTheLedger(LedgerCase):
	def test_an_invoice_is_a_debit_and_a_receipt_a_credit(self):
		invoice = self._invoice(10000, days_ago=5)
		self._receipt(4000, days_ago=2, against=[(invoice.name, 4000)])
		entries = self._ledger()["entries"]
		self.assertEqual([e["voucher_type"] for e in entries], ["Sales Invoice", "Payment Entry"])
		self.assertEqual((entries[0]["debit"], entries[0]["credit"]), (10000, 0))
		self.assertEqual((entries[1]["debit"], entries[1]["credit"]), (0, 4000))

	def test_the_balance_runs(self):
		invoice = self._invoice(10000, days_ago=5)
		self._receipt(4000, days_ago=2, against=[(invoice.name, 4000)])
		self._invoice(2500, days_ago=1)
		self.assertEqual([e["balance"] for e in self._ledger()["entries"]], [10000, 6000, 8500])

	def test_the_closing_balance_is_what_the_general_ledger_says(self):
		invoice = self._invoice(10000, days_ago=5)
		self._receipt(4000, days_ago=2, against=[(invoice.name, 4000)])
		self._receipt(1500, days_ago=1)  # not put against any invoice
		out = self._ledger()
		self.assertEqual(flt(out["closing"], 2), flt(self._gl_balance(), 2))
		self.assertEqual(flt(out["closing"], 2), 4500)

	def test_what_came_before_the_period_is_the_opening_balance(self):
		self._invoice(7000, days_ago=40)
		self._invoice(1000, days_ago=3)
		out = self._ledger(from_date=add_days(today(), -10))
		self.assertEqual(out["opening"], 7000)
		self.assertEqual(len(out["entries"]), 1)
		self.assertEqual(out["entries"][0]["balance"], 8000)
		self.assertEqual(out["closing"], 8000)

	def test_a_receipt_against_several_invoices_is_one_row(self):
		"""Five GL rows, one thing that happened."""
		first, second = self._invoice(3000, days_ago=6), self._invoice(2000, days_ago=5)
		receipt = self._receipt(5000, days_ago=1, against=[(first.name, 3000), (second.name, 2000)])
		rows = [e for e in self._ledger()["entries"] if e["voucher_no"] == receipt.name]
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["credit"], 5000)

	def test_the_totals_explain_the_closing_balance(self):
		invoice = self._invoice(10000, days_ago=5)
		self._receipt(4000, days_ago=2, against=[(invoice.name, 4000)])
		out = self._ledger()
		self.assertEqual(out["opening"] + out["total_debit"] - out["total_credit"], out["closing"])

	def test_nothing_in_the_period_still_reports_the_balance(self):
		self._invoice(7000, days_ago=40)
		out = self._ledger(from_date=add_days(today(), -10))
		self.assertEqual(out["entries"], [])
		self.assertEqual(out["closing"], 7000)

	def test_a_reversed_range_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self._ledger(from_date=today(), to_date=add_days(today(), -5))

	def test_it_names_the_customer(self):
		out = self._ledger()
		self.assertEqual(
			out["customer_name"], frappe.db.get_value("Customer", self.customer, "customer_name")
		)
		self.assertEqual(getdate(out["to_date"]), getdate(today()))


class TestWhoseCustomer(LedgerCase):
	def _put_on_sales_team(self, sales_person):
		customer = frappe.get_doc("Customer", self.customer)
		customer.append("sales_team", {"sales_person": sales_person, "allocated_percentage": 100})
		customer.flags.ignore_mandatory = True
		customer.save(ignore_permissions=True)

	def test_a_stranger_does_not_own_them(self):
		self.assertFalse(cl.owns(self.mine, self.customer))

	def test_being_on_the_sales_team_makes_them_yours(self):
		self._put_on_sales_team(self.mine)
		self.assertTrue(cl.owns(self.mine, self.customer))
		self.assertFalse(cl.owns(self.theirs, self.customer))

	def test_so_does_having_billed_them(self):
		"""Some 750 customers have no Sales Team; the salesman who invoices
		one every week must not be refused its ledger."""
		self._invoice(1000, sales_person=self.mine)
		self.assertTrue(cl.owns(self.mine, self.customer))
		self.assertFalse(cl.owns(self.theirs, self.customer))

	def test_nobody_owns_nothing(self):
		self.assertFalse(cl.owns(None, self.customer))
		self.assertFalse(cl.owns(self.mine, ""))

	def test_the_customer_list_is_only_your_own(self):
		self._invoice(1000, sales_person=self.mine)
		mine = [c["customer"] for c in cl.customers(self.company, sales_person=self.mine)]
		theirs = [c["customer"] for c in cl.customers(self.company, sales_person=self.theirs)]
		self.assertIn(self.customer, mine)
		self.assertNotIn(self.customer, theirs)

	def test_the_list_carries_the_ledger_balance(self):
		invoice = self._invoice(10000, sales_person=self.mine)
		self._receipt(4000, against=[(invoice.name, 4000)])
		row = next(
			c for c in cl.customers(self.company, sales_person=self.mine) if c["customer"] == self.customer
		)
		self.assertEqual(flt(row["balance"], 2), 6000)

	def test_search_narrows_the_list(self):
		self._invoice(1000, sales_person=self.mine)
		name = frappe.db.get_value("Customer", self.customer, "customer_name")
		found = cl.customers(self.company, sales_person=self.mine, search=name[:8])
		self.assertIn(self.customer, [c["customer"] for c in found])
		self.assertEqual(cl.customers(self.company, sales_person=self.mine, search="zzz-no-such-shop"), [])
