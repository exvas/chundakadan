"""A ledger laid out the old software's way, and adding up."""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, getdate, today

from chundakadan.chundakadan.report.consolidated_general_ledger import consolidated_general_ledger as cgl
from chundakadan.testing import a_company, a_customer, a_stock_item, a_warehouse


def _line(voucher, debit=0, credit=0, date="2026-04-06", name="Sales", description=""):
	return frappe._dict(
		posting_date=date,
		voucher_type="Sales Invoice",
		voucher_no=voucher,
		voucher_name=name,
		debit=debit,
		credit=credit,
		description=description,
	)


class TestTheLayout(FrappeTestCase):
	"""KURIKKAL INTERIO's page from the old software, 01-04-26 onwards:
	opening 3,32,131 Dr, then 6,720 and 10,420 of sales on the 6th."""

	def _ledger(self, opening=(332131, 0), lines=None, heading=None):
		lines = (
			lines
			if lines is not None
			else [
				_line("CDN/26-27/216", debit=6720),
				_line("CDN/26-27/182", debit=10420),
				_line("CDN/26-27/218", debit=720, date="2026-04-07"),
			]
		)
		return cgl.build_ledger(heading, getdate("2026-04-01"), opening, lines)

	def test_it_opens_with_the_balance_brought_forward(self):
		first = self._ledger()[0]
		self.assertEqual(first["description"], cgl.OPENING)
		self.assertEqual(first["posting_date"], getdate("2026-04-01"))
		self.assertEqual(first["debit"], 332131)
		self.assertIsNone(first["credit"])

	def test_a_credit_opening_sits_on_the_credit_side(self):
		first = self._ledger(opening=(0, 16378745.01))[0]
		self.assertIsNone(first["debit"])
		self.assertEqual(first["credit"], 16378745.01)

	def test_the_opening_is_the_net_of_what_came_before(self):
		first = self._ledger(opening=(500000, 167869))[0]
		self.assertEqual(first["debit"], 332131)

	def test_the_balance_runs_and_says_which_side(self):
		rows = self._ledger()[1:4]
		self.assertEqual([r["balance"] for r in rows], [338851, 349271, 349991])
		self.assertEqual({r["side"] for r in rows}, {"Dr"})

	def test_a_balance_that_swings_to_credit_is_marked_cr_and_stays_positive(self):
		rows = self._ledger(opening=(1000, 0), lines=[_line("BR-1", credit=1500, name="Receipt")])
		self.assertEqual(rows[1]["balance"], 500)
		self.assertEqual(rows[1]["side"], "Cr")

	def test_a_settled_balance_has_no_side(self):
		rows = self._ledger(opening=(1000, 0), lines=[_line("BR-1", credit=1000, name="Receipt")])
		self.assertEqual((rows[1]["balance"], rows[1]["side"]), (0, ""))

	def test_a_date_is_printed_once_for_the_day(self):
		rows = self._ledger()[1:4]
		self.assertEqual(
			[r["posting_date"] for r in rows], [getdate("2026-04-06"), None, getdate("2026-04-07")]
		)

	def test_a_voucher_name_is_printed_once_for_a_run(self):
		rows = self._ledger()[1:4]
		self.assertEqual([r["voucher_name"] for r in rows], ["Sales", None, "Sales"])

	def test_a_different_voucher_on_the_same_day_names_itself(self):
		rows = self._ledger(
			lines=[
				_line("PI-1", credit=4146, date="2026-04-23", name="Purchase"),
				_line("CDN/26-27/822", debit=5497, date="2026-04-23", name="Sales"),
			]
		)[1:3]
		self.assertEqual([r["voucher_name"] for r in rows], ["Purchase", "Sales"])
		self.assertEqual([r["posting_date"] for r in rows], [getdate("2026-04-23"), None])

	def test_a_line_shows_its_amount_on_one_side_only(self):
		row = self._ledger()[1]
		self.assertEqual(row["debit"], 6720)
		self.assertIsNone(row["credit"])

	def test_it_closes_on_totals_that_explain_the_balance(self):
		closing = self._ledger()[-1]
		self.assertEqual(closing["description"], cgl.CLOSING)
		self.assertEqual(closing["debit"], 332131 + 6720 + 10420 + 720)
		self.assertEqual(closing["debit"] - closing["credit"], closing["balance"])
		self.assertEqual(closing["side"], "Dr")

	def test_an_account_s_ledger_carries_a_heading_and_a_gap_after(self):
		rows = self._ledger(heading="2110 Creditors")
		self.assertEqual(rows[0], {"description": "2110 Creditors", "bold": 1})
		self.assertEqual(rows[1]["description"], cgl.OPENING)
		self.assertEqual(rows[-1], {})

	def test_a_party_s_ledger_has_no_heading(self):
		self.assertEqual(self._ledger()[0]["description"], cgl.OPENING)

	def test_a_ledger_with_nothing_in_the_period_is_opening_and_closing(self):
		rows = self._ledger(lines=[])
		self.assertEqual([r["description"] for r in rows], [cgl.OPENING, cgl.CLOSING])
		self.assertEqual(rows[-1]["balance"], 332131)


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
		for doctype, field, children in (
			("Sales Invoice", "customer", ["Sales Invoice Item"]),
			("Payment Entry", "party", ["Payment Entry Reference"]),
		):
			for name in frappe.get_all(doctype, filters={field: self.customer}, pluck="name"):
				frappe.db.delete("GL Entry", {"voucher_type": doctype, "voucher_no": name})
				frappe.db.delete("Payment Ledger Entry", {"voucher_type": doctype, "voucher_no": name})
				for child in children:
					frappe.db.delete(child, {"parent": name})
				frappe.db.delete(doctype, {"name": name})

	def _invoice(self, amount, days_ago=0):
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
				"custom_ignore_overdue_restriction": 1,
				"items": [{"item_code": self.item, "qty": 1, "rate": amount, "warehouse": self.warehouse}],
			}
		)
		doc.flags.ignore_mandatory = True
		doc.insert(ignore_permissions=True)
		doc.submit()
		return doc

	def _receipt(self, amount, days_ago=0):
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
		doc.flags.ignore_mandatory = True
		doc.insert(ignore_permissions=True)
		doc.submit()
		return doc

	def _run(self, **extra):
		filters = {"company": self.company, "from_date": add_days(today(), -10), "to_date": today()}
		filters.update(extra)
		return cgl.execute(filters)

	def _party(self, **extra):
		return self._run(party_type="Customer", party=self.customer, **extra)

	def _gl_balance(self):
		return flt(
			frappe.db.sql(
				"""select sum(debit) - sum(credit) from `tabGL Entry`
				   where party_type = 'Customer' and party = %s and company = %s and is_cancelled = 0""",
				(self.customer, self.company),
			)[0][0]
		)


class TestAPartyLedger(LedgerCase):
	def test_the_columns_are_the_old_software_s(self):
		columns = [c["label"] for c in self._party()[0] if c.get("label")]
		self.assertEqual(
			columns, ["Date", "VCh Name", "VCh No", "Description", "Debit", "Credit", "Balance", "Dr/Cr"]
		)

	def test_the_heading_names_the_company_the_party_and_the_period(self):
		message = self._party()[2]
		self.assertIn(self.company.upper(), message)
		self.assertIn(frappe.db.get_value("Customer", self.customer, "customer_name"), message)
		self.assertIn("Ledger Of", message)

	def test_an_invoice_is_a_sales_line_on_the_debit_side(self):
		invoice = self._invoice(1500, days_ago=2)
		row = next(r for r in self._party()[1] if r.get("voucher_no") == invoice.name)
		self.assertEqual(row["voucher_name"], "Sales")
		self.assertEqual(flt(row["debit"], 2), flt(invoice.grand_total, 2))
		self.assertIsNone(row["credit"])

	def test_a_receipt_names_the_bank_it_came_into(self):
		self._invoice(5000, days_ago=3)
		receipt = self._receipt(2000, days_ago=1)
		row = next(r for r in self._party()[1] if r.get("voucher_no") == receipt.name)
		self.assertEqual(row["voucher_name"], "Receipt")
		self.assertEqual(
			row["description"], frappe.db.get_value("Account", self.bank, "account_name").upper()
		)
		self.assertEqual(flt(row["credit"], 2), 2000)

	def test_it_closes_on_what_the_general_ledger_says(self):
		"""The whole point of a ledger: it ties."""
		self._invoice(5000, days_ago=3)
		self._receipt(2000, days_ago=1)
		closing = self._party()[1][-1]
		balance = self._gl_balance()
		self.assertEqual(flt(closing["balance"], 2), abs(flt(balance, 2)))
		self.assertEqual(closing["side"], "Dr" if balance > 0 else "Cr")

	def test_what_came_before_the_period_is_the_opening_balance(self):
		old = self._invoice(4000, days_ago=40)
		self._invoice(1000, days_ago=2)
		data = self._party()[1]
		self.assertEqual(flt(data[0]["debit"], 2), flt(old.grand_total, 2))
		self.assertNotIn(old.name, [r.get("voucher_no") for r in data])

	def test_an_opening_entry_is_opening_balance_whatever_its_date(self):
		"""The brought-forward balances were posted on the day the books
		opened. A ledger run from that day must not list a supplier's whole
		opening balance as that morning's purchase -- which is what the
		first cut of this report did with SUJIN INDUSTRIES' 1.63 crore."""
		invoice = self._invoice(3000, days_ago=2)
		frappe.db.set_value("GL Entry", {"voucher_no": invoice.name}, "is_opening", "Yes")
		data = self._party()[1]
		self.assertNotIn(invoice.name, [r.get("voucher_no") for r in data])
		self.assertEqual(flt(data[0]["debit"], 2), flt(invoice.grand_total, 2))

	def test_a_party_needs_its_type(self):
		with self.assertRaises(frappe.ValidationError):
			self._run(party=self.customer)


class TestAllAccounts(LedgerCase):
	def test_each_account_is_its_own_ledger(self):
		self._invoice(1000, days_ago=1)
		data = self._run()[1]
		headings = [r for r in data if r.get("bold") and r.get("description") not in (cgl.CLOSING,)]
		closings = [r for r in data if r.get("description") == cgl.CLOSING]
		self.assertTrue(headings)
		self.assertEqual(len(headings), len(closings))

	def test_the_customer_is_named_on_a_line_of_the_debtors_ledger(self):
		invoice = self._invoice(1000, days_ago=1)
		data = self._run(account=self.receivable)[1]
		row = next(r for r in data if r.get("voucher_no") == invoice.name)
		self.assertIn(frappe.db.get_value("Customer", self.customer, "customer_name"), row["description"])

	def test_the_account_filter_narrows_to_that_account(self):
		self._invoice(1000, days_ago=1)
		data = self._run(account=self.receivable)[1]
		self.assertEqual(len([r for r in data if r.get("description") == cgl.CLOSING]), 1)

	def test_the_ledgers_together_balance(self):
		"""Every debit has its credit, so all the closings net to nothing --
		for balance sheet and profit accounts taken from the same start."""
		self._invoice(2500, days_ago=3)
		data = self._run(from_date=add_days(today(), -4000))[1]
		closings = [r for r in data if r.get("description") == cgl.CLOSING]
		net = sum((r["balance"] if r["side"] == "Dr" else -r["balance"]) for r in closings)
		self.assertAlmostEqual(net, 0, places=2)

	def test_the_dates_and_the_company_are_required(self):
		for filters in ({}, {"company": self.company}, {"company": self.company, "from_date": today()}):
			with self.assertRaises(frappe.ValidationError):
				cgl.execute(filters)

	def test_a_reversed_range_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self._run(from_date=today(), to_date=add_days(today(), -3))
