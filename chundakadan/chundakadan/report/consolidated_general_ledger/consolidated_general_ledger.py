# Copyright (c) 2026, Chundakadan and contributors
"""The whole company's ledger on one sheet, account by account.

Laid out the way the accountants asked for it: every account is a block --
its code and name with the block's totals, an Initial Balance line, each
voucher with the balance after it, and a Total line -- one block after
another down the page. ERPNext's own General Ledger gives one account or one
party at a time; this is all of them, in the order of the chart.

One line per voucher per account. A receipt put against fourteen invoices is
fourteen rows in the General Ledger and one thing that happened, so it is
shown as the one -- debits and credits summed, never netted, so every block
still adds up to the Trial Balance.

Initial Balance follows the books, not the calendar: a balance sheet account
carries everything before From Date, while an income or expense account
starts from the first day of its financial year, because that is where its
balance was closed off to the previous year's profit.

An opening entry is part of the Initial Balance whatever date it carries.
The balances brought over from the old software were posted on the day the
books opened, 13-09-2026; a ledger run from that day would otherwise list a
supplier's whole brought-forward balance as that morning's purchase.
"""

import frappe
from frappe import _
from frappe.utils import add_days, cstr, flt, getdate

INITIAL = "Initial Balance"


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.get("company"):
		frappe.throw(_("Select a Company"))
	if not (filters.get("from_date") and filters.get("to_date")):
		frappe.throw(_("Select From Date and To Date"))
	filters.from_date, filters.to_date = getdate(filters.from_date), getdate(filters.to_date)
	if filters.from_date > filters.to_date:
		frappe.throw(_("From Date cannot be after To Date"))

	accounts = get_accounts(filters)
	data = build_blocks(accounts, get_openings(filters, accounts), get_lines(filters, accounts))
	# nothing here is fixed to one company's books: the blocks are whichever
	# accounts the filters reach, and the currency columns appear only when
	# one of those accounts is kept in another currency
	foreign = any(row.get("currency_code") for row in data)
	return get_columns(filters, with_currency=foreign), data


def get_columns(filters, with_currency=False):
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")
	columns = [
		{"label": _("Code"), "fieldname": "code", "fieldtype": "Data", "width": 90},
		{"label": _("Account Name"), "fieldname": "account_name", "fieldtype": "Data", "width": 380},
		{"label": _("Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 100},
		{"label": _("Partner"), "fieldname": "partner", "fieldtype": "Data", "width": 240},
	]
	if with_currency:
		columns += [
			{"label": _("Currency"), "fieldname": "amount_currency", "fieldtype": "Float", "width": 110},
			{"label": _("Currency Code"), "fieldname": "currency_code", "fieldtype": "Data", "width": 100},
		]
	columns += [
		{
			"label": _("Debit"),
			"fieldname": "debit",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 130,
		},
		{
			"label": _("Credit"),
			"fieldname": "credit",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 130,
		},
		{
			"label": _("Balance"),
			"fieldname": "balance",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 140,
		},
		{
			"label": _("Voucher Type"),
			"fieldname": "voucher_type",
			"fieldtype": "Data",
			"width": 130,
		},
		{
			"label": _("Voucher"),
			"fieldname": "voucher_no",
			"fieldtype": "Dynamic Link",
			"options": "voucher_type",
			"width": 160,
		},
		{"fieldname": "currency", "fieldtype": "Data", "hidden": 1, "default": currency},
	]
	return columns


def get_accounts(filters):
	"""Ledger accounts in chart order, keyed by name."""
	conditions = {"company": filters.company, "is_group": 0}
	if filters.get("account"):
		lft, rgt = frappe.db.get_value("Account", filters.account, ["lft", "rgt"]) or (None, None)
		if lft is None:
			frappe.throw(_("Account {0} does not exist").format(filters.account))
		# a group account means every ledger under it
		conditions.update({"lft": [">=", lft], "rgt": ["<=", rgt]})
	rows = frappe.get_all(
		"Account",
		filters=conditions,
		fields=["name", "account_number", "account_name", "report_type", "account_currency"],
		order_by="lft",
	)
	company_currency = frappe.get_cached_value("Company", filters.company, "default_currency")
	for row in rows:
		row.foreign = bool(row.account_currency) and row.account_currency != company_currency
	return {row.name: row for row in rows}


def _year_start(filters):
	from erpnext.accounts.utils import get_fiscal_year

	try:
		return getdate(get_fiscal_year(filters.from_date, company=filters.company)[1])
	except Exception:
		# no financial year covers From Date: nothing was closed off, so the
		# income and expense accounts carry whatever came before
		return None


def get_openings(filters, accounts):
	"""Debit and credit before the period, per account."""
	if not accounts:
		return {}
	year_start = _year_start(filters)
	rows = frappe.db.sql(
		"""
		select gl.account,
		       sum(gl.debit) as debit, sum(gl.credit) as credit,
		       sum(gl.debit_in_account_currency) - sum(gl.credit_in_account_currency) as amount_currency
		from `tabGL Entry` gl
		join `tabAccount` acc on acc.name = gl.account
		where gl.company = %(company)s and gl.is_cancelled = 0
		  and gl.account in %(accounts)s
		  and (gl.posting_date < %(from_date)s
		       or (gl.is_opening = 'Yes' and gl.posting_date <= %(to_date)s))
		  {party}
		  and (acc.report_type = 'Balance Sheet'
		       or %(year_start)s is null
		       or gl.posting_date >= %(year_start)s)
		group by gl.account
		""".format(party=_party_condition(filters)),
		{
			"company": filters.company,
			"accounts": list(accounts),
			"from_date": filters.from_date,
			"to_date": filters.to_date,
			"year_start": year_start,
			**_party_values(filters),
		},
		as_dict=True,
	)
	return {row.account: row for row in rows}


def _party_condition(filters):
	"""Narrow to one party type, or one party: a supplier's whole ledger
	across every account it touches, laid out the same way."""
	parts = []
	if filters.get("party_type"):
		parts.append("and gl.party_type = %(party_type)s")
	if filters.get("party"):
		parts.append("and gl.party = %(party)s")
	return " ".join(parts)


def _party_values(filters):
	return {key: filters[key] for key in ("party_type", "party") if filters.get(key)}


def get_lines(filters, accounts):
	"""One row per voucher per account per party, in date order."""
	if not accounts:
		return []
	rows = frappe.db.sql(
		"""
		select gl.account, gl.posting_date, gl.voucher_type, gl.voucher_no,
		       gl.party_type, gl.party,
		       sum(gl.debit) as debit, sum(gl.credit) as credit,
		       sum(gl.debit_in_account_currency) - sum(gl.credit_in_account_currency) as amount_currency,
		       min(gl.remarks) as remarks, min(gl.creation) as entered
		from `tabGL Entry` gl
		where gl.company = %(company)s and gl.is_cancelled = 0
		  and gl.account in %(accounts)s
		  and gl.posting_date between %(from_date)s and %(to_date)s
		  and ifnull(gl.is_opening, 'No') <> 'Yes'
		  {party}
		group by gl.account, gl.posting_date, gl.voucher_type, gl.voucher_no, gl.party_type, gl.party
		order by gl.posting_date, entered, gl.voucher_no
		""".format(party=_party_condition(filters)),
		{
			"company": filters.company,
			"accounts": list(accounts),
			"from_date": filters.from_date,
			"to_date": filters.to_date,
			**_party_values(filters),
		},
		as_dict=True,
	)
	names = _party_names(rows)
	for row in rows:
		row.partner = names.get((row.party_type, row.party)) or row.party or ""
	return rows


def _party_names(rows):
	"""The shop's name, not its code: the codes are numbers here."""
	names = {}
	for party_type, field in (
		("Customer", "customer_name"),
		("Supplier", "supplier_name"),
		("Employee", "employee_name"),
	):
		parties = {r.party for r in rows if r.party_type == party_type and r.party}
		if not parties:
			continue
		for name, label in frappe.get_all(
			party_type, filters={"name": ["in", list(parties)]}, fields=["name", field], as_list=True
		):
			names[(party_type, name)] = label
	return names


def _line_label(row):
	"""The voucher, then what it was for."""
	remarks = " ".join(cstr(row.get("remarks")).split())
	if remarks.lower() in ("", "no remarks"):
		return cstr(row.voucher_no)
	return f"{row.voucher_no} {remarks}"[:140]


def build_blocks(accounts, openings, lines):
	"""Lay the accounts out one block after another.

	Pure: takes what the three queries returned, so the arithmetic -- the
	running balance, and the header and Total line agreeing with the lines
	between them -- can be tested without a ledger.
	"""
	by_account = {}
	for line in lines:
		by_account.setdefault(line.account, []).append(line)

	data = []
	for name, account in accounts.items():
		opening = openings.get(name) or frappe._dict()
		moves = by_account.get(name) or []
		open_debit, open_credit = flt(opening.get("debit")), flt(opening.get("credit"))
		if not moves and not open_debit and not open_credit:
			continue  # an account nothing has ever touched is not a block

		code = cstr(account.account_number)
		title = cstr(account.account_name) or name
		currency_code = account.account_currency if account.get("foreign") else None

		balance = open_debit - open_credit
		rows = [
			{
				"account_name": INITIAL,
				"amount_currency": flt(opening.get("amount_currency")) if currency_code else None,
				"currency_code": currency_code,
				"debit": open_debit,
				"credit": open_credit,
				"balance": balance,
			}
		]
		total_debit, total_credit = open_debit, open_credit
		for move in moves:
			debit, credit = flt(move.debit), flt(move.credit)
			balance += debit - credit
			total_debit += debit
			total_credit += credit
			rows.append(
				{
					"account_name": _line_label(move),
					"posting_date": move.posting_date,
					"partner": move.get("partner"),
					"amount_currency": flt(move.get("amount_currency")) if currency_code else None,
					"currency_code": currency_code,
					"debit": debit,
					"credit": credit,
					"balance": balance,
					"voucher_type": move.voucher_type,
					"voucher_no": move.voucher_no,
				}
			)

		totals = {"debit": total_debit, "credit": total_credit, "balance": balance, "bold": 1}
		data.append({"code": code, "account_name": title, **totals})
		data.extend(rows)
		data.append({"account_name": " ".join(filter(None, [_("Total"), code, title])), **totals})
	return data
