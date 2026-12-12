"""Every account a block, and every block adding up."""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, flt, today

from chundakadan.chundakadan.report.consolidated_general_ledger import consolidated_general_ledger as cgl
from chundakadan.testing import a_company, a_customer, a_stock_item, a_warehouse


def _account(number, name, **extra):
	return frappe._dict(
		name=f"{number} - {name} - X",
		account_number=number,
		account_name=name,
		report_type="Balance Sheet",
		account_currency="INR",
		foreign=False,
		**extra,
	)


def _line(account, voucher, debit=0, credit=0, date="2026-01-05", **extra):
	return frappe._dict(
		account=account.name,
		posting_date=date,
		voucher_type="Journal Entry",
		voucher_no=voucher,
		debit=debit,
		credit=credit,
		remarks="No Remarks",
		partner="",
		**extra,
	)


class TestTheBlocks(FrappeTestCase):
	"""The layout the accountants sent: header with totals, Initial
	Balance, the vouchers with a running balance, and a Total line."""

	def setUp(self):
		self.bank = _account("1201", "Bank")
		self.cash = _account("1110", "Cash")
		self.accounts = {self.bank.name: self.bank, self.cash.name: self.cash}

	def _blocks(self, openings=None, lines=()):
		return cgl.build_blocks(self.accounts, openings or {}, list(lines))

	def test_a_block_is_header_initial_lines_total(self):
		data = self._blocks(lines=[_line(self.bank, "JV-1", debit=500), _line(self.bank, "JV-2", credit=200)])
		self.assertEqual(
			[row["account_name"] for row in data],
			["Bank", cgl.INITIAL, "JV-1", "JV-2", "Total 1201 Bank"],
		)
		self.assertEqual(data[0]["code"], "1201")

	def test_the_balance_runs_from_the_initial_balance(self):
		openings = {self.bank.name: frappe._dict(debit=1000, credit=400)}
		data = self._blocks(
			openings, [_line(self.bank, "JV-1", debit=500), _line(self.bank, "JV-2", credit=200)]
		)
		self.assertEqual([row["balance"] for row in data[1:4]], [600, 1100, 900])

	def test_the_header_and_the_total_line_agree_with_what_is_between_them(self):
		openings = {self.bank.name: frappe._dict(debit=1000, credit=400)}
		data = self._blocks(
			openings, [_line(self.bank, "JV-1", debit=500), _line(self.bank, "JV-2", credit=200)]
		)
		header, total, body = data[0], data[-1], data[1:-1]
		for row in (header, total):
			self.assertEqual(row["debit"], sum(r["debit"] for r in body))
			self.assertEqual(row["credit"], sum(r["credit"] for r in body))
			self.assertEqual(row["balance"], body[-1]["balance"])
		self.assertEqual(header["debit"] - header["credit"], header["balance"])

	def test_an_account_nothing_touched_is_not_a_block(self):
		data = self._blocks(lines=[_line(self.bank, "JV-1", debit=500)])
		self.assertNotIn("Cash", [row["account_name"] for row in data])

	def test_an_account_with_only_an_opening_balance_still_shows(self):
		data = self._blocks({self.cash.name: frappe._dict(debit=250, credit=0)})
		self.assertEqual([row["account_name"] for row in data], ["Cash", cgl.INITIAL, "Total 1110 Cash"])
		self.assertEqual(data[0]["balance"], 250)

	def test_the_accounts_come_in_the_order_given(self):
		data = self._blocks(lines=[_line(self.cash, "JV-9", debit=1), _line(self.bank, "JV-1", debit=1)])
		self.assertEqual([row["code"] for row in data if row.get("code")], ["1201", "1110"])

	def test_a_line_names_its_voucher_and_what_it_was_for(self):
		line = _line(self.bank, "BR-CA-26-0001", debit=10)
		line.remarks = "Amount  INR 10 received\nfrom ROSE TRADERS"
		data = self._blocks(lines=[line])
		self.assertEqual(data[2]["account_name"], "BR-CA-26-0001 Amount INR 10 received from ROSE TRADERS")
		self.assertEqual(data[2]["voucher_no"], "BR-CA-26-0001")

	def test_no_remarks_is_not_printed_as_a_remark(self):
		self.assertEqual(self._blocks(lines=[_line(self.bank, "JV-1", debit=1)])[2]["account_name"], "JV-1")

	def test_only_a_foreign_currency_account_carries_the_currency_columns(self):
		usd = _account("1202", "Bank USD")
		usd.account_currency, usd.foreign = "USD", True
		accounts = {self.bank.name: self.bank, usd.name: usd}
		data = cgl.build_blocks(
			accounts,
			{},
			[_line(self.bank, "JV-1", debit=1), _line(usd, "JV-2", debit=3670, amount_currency=1000)],
		)
		by_voucher = {row.get("voucher_no"): row for row in data}
		self.assertEqual(by_voucher["JV-2"]["currency_code"], "USD")
		self.assertEqual(by_voucher["JV-2"]["amount_currency"], 1000)
		self.assertIsNone(by_voucher["JV-1"]["currency_code"])


class LedgerCase(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		self.company = a_company()
		self.customer = a_customer(self.company) if self.company else None
		self.item = a_stock_item()
		self.warehouse = a_warehouse(self.company) if self.company else None
		if not (self.company and self.customer and self.item):
			self.skipTest("this bench cannot build a Sales Invoice")
		self.receivable = frappe.get_cached_value("Company", self.company, "default_receivable_account")
		for name in frappe.get_all("Sales Invoice", filters={"customer": self.customer}, pluck="name"):
			frappe.db.delete("GL Entry", {"voucher_type": "Sales Invoice", "voucher_no": name})
			frappe.db.delete("Payment Ledger Entry", {"voucher_type": "Sales Invoice", "voucher_no": name})
			frappe.db.delete("Sales Invoice Item", {"parent": name})
			frappe.db.delete("Sales Invoice", {"name": name})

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

	def _run(self, **extra):
		filters = {"company": self.company, "from_date": add_days(today(), -10), "to_date": today()}
		filters.update(extra)
		return cgl.execute(filters)


class TestAgainstTheBooks(LedgerCase):
	def test_an_invoice_lands_in_the_customer_s_account_block(self):
		invoice = self._invoice(1500, days_ago=2)
		_columns, data = self._run(party_type="Customer", party=self.customer)
		line = next(row for row in data if row.get("voucher_no") == invoice.name)
		self.assertEqual(flt(line["debit"], 2), flt(invoice.grand_total, 2))
		self.assertEqual(line["partner"], frappe.db.get_value("Customer", self.customer, "customer_name"))

	def test_what_came_before_the_period_is_the_initial_balance(self):
		old = self._invoice(4000, days_ago=40)
		self._invoice(1000, days_ago=2)
		_columns, data = self._run(party_type="Customer", party=self.customer, account=self.receivable)
		initial = next(row for row in data if row["account_name"] == cgl.INITIAL)
		self.assertEqual(flt(initial["balance"], 2), flt(old.grand_total, 2))
		self.assertNotIn(old.name, [row.get("voucher_no") for row in data])

	def test_an_opening_entry_is_initial_balance_whatever_its_date(self):
		"""The brought-forward balances were posted on the day the books
		opened. A ledger run from that day must not list a supplier's whole
		opening balance as that morning's purchase -- which is what the
		first cut of this report did with SUJIN INDUSTRIES' 1.63 crore."""
		invoice = self._invoice(3000, days_ago=2)
		frappe.db.set_value("GL Entry", {"voucher_no": invoice.name}, "is_opening", "Yes")
		_columns, data = self._run(party_type="Customer", party=self.customer, account=self.receivable)
		self.assertNotIn(invoice.name, [row.get("voucher_no") for row in data])
		initial = next(row for row in data if row["account_name"] == cgl.INITIAL)
		self.assertEqual(flt(initial["debit"], 2), flt(invoice.grand_total, 2))
		self.assertEqual(flt(data[0]["balance"], 2), flt(invoice.grand_total, 2))

	def test_every_block_closes_on_what_the_general_ledger_says(self):
		"""The whole point of a ledger: it ties."""
		self._invoice(2500, days_ago=3)
		_columns, data = self._run()
		headers = [row for row in data if row.get("code") is not None and row.get("bold")]
		self.assertTrue(headers)
		numbers = dict(
			frappe.get_all(
				"Account",
				filters={"company": self.company, "is_group": 0},
				fields=["account_number", "name"],
				as_list=True,
			)
		)
		checked = 0
		for header in headers[:25]:
			account = numbers.get(header["code"])
			if not account or frappe.db.get_value("Account", account, "report_type") != "Balance Sheet":
				continue
			gl = frappe.db.sql(
				"""select sum(debit) - sum(credit) from `tabGL Entry`
				   where account = %s and company = %s and is_cancelled = 0 and posting_date <= %s""",
				(account, self.company, today()),
			)[0][0]
			self.assertEqual(flt(header["balance"], 2), flt(gl, 2), account)
			checked += 1
		self.assertTrue(checked, "no balance sheet account was checked")

	def test_the_account_filter_narrows_to_that_account(self):
		self._invoice(1000, days_ago=1)
		_columns, data = self._run(account=self.receivable)
		codes = {row["code"] for row in data if row.get("code")}
		self.assertEqual(codes, {frappe.db.get_value("Account", self.receivable, "account_number") or ""})

	def test_the_currency_columns_are_left_out_when_nothing_needs_them(self):
		self._invoice(1000, days_ago=1)
		columns, _data = self._run(account=self.receivable)
		self.assertNotIn("currency_code", [c["fieldname"] for c in columns])

	def test_the_dates_and_the_company_are_required(self):
		for filters in ({}, {"company": self.company}, {"company": self.company, "from_date": today()}):
			with self.assertRaises(frappe.ValidationError):
				cgl.execute(filters)

	def test_a_reversed_range_is_refused(self):
		with self.assertRaises(frappe.ValidationError):
			self._run(from_date=today(), to_date=add_days(today(), -3))
