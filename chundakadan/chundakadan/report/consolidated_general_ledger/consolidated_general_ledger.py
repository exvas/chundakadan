# Copyright (c) 2026, Chundakadan and contributors
"""A ledger the way the office has always read one.

The layout is the old software's: Date, VCh Name, VCh No, Description,
Debit, Credit and a balance marked Dr or Cr, opening with the balance
brought forward. A date or a voucher name is printed once and left blank on
the rows under it that share it, so a day's sales read as one group.

Pick a party and it is that party's ledger, the page the office hands a
customer. Leave the party out and it is every account the filters reach, one
ledger after another in the order of the chart, each with its own heading
and closing line.

One line per voucher. A receipt put against fourteen invoices is fourteen
rows in the General Ledger and one thing that happened, so it is shown as
the one -- debits and credits summed, never netted, so a ledger still adds
up to the Trial Balance.

The opening balance follows the books, not the calendar: a balance sheet
account carries everything before From Date, an income or expense account
starts from the first day of its financial year, and an opening entry counts
whatever date it carries. The balances brought over from the old software
were posted on the day the books opened, 13-09-2026; a ledger run from that
day would otherwise list a supplier's whole brought-forward balance as that
morning's purchase.
"""

import frappe
from frappe import _
from frappe.utils import cstr, flt, formatdate, getdate

OPENING = "Opening balance"
CLOSING = "Closing balance"

PARTY_NAME_FIELD = {"Customer": "customer_name", "Supplier": "supplier_name", "Employee": "employee_name"}

#: what the office calls each kind of voucher; the second name is for a return
VOUCHER_NAMES = {
	"Sales Invoice": ("Sales", "Sales Return"),
	"Purchase Invoice": ("Purchase", "Purchase Return"),
	"Journal Entry": ("Journal", "Journal"),
	"Delivery Note": ("Delivery", "Delivery Return"),
	"Purchase Receipt": ("Receipt Note", "Receipt Return"),
	"Stock Entry": ("Stock", "Stock"),
	"Stock Reconciliation": ("Stock Adj.", "Stock Adj."),
	"Expense Claim": ("Expense", "Expense"),
	"Salary Slip": ("Salary", "Salary"),
	"Period Closing Voucher": ("Closing", "Closing"),
}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	if not filters.get("company"):
		frappe.throw(_("Select a Company"))
	if not (filters.get("from_date") and filters.get("to_date")):
		frappe.throw(_("Select From Date and To Date"))
	filters.from_date, filters.to_date = getdate(filters.from_date), getdate(filters.to_date)
	if filters.from_date > filters.to_date:
		frappe.throw(_("From Date cannot be after To Date"))
	if filters.get("party") and not filters.get("party_type"):
		frappe.throw(_("Select the Party Type for {0}").format(filters.party))

	accounts = get_accounts(filters)
	openings = get_openings(filters, accounts)
	lines = get_lines(filters, accounts)

	if filters.get("party"):
		# one party, one ledger: whichever accounts it touches, read together
		data = build_ledger(None, filters.from_date, _sum_openings(openings.values()), lines)
		subject = _party_name(filters.party_type, filters.party)
	else:
		data = []
		by_account = {}
		for line in lines:
			by_account.setdefault(line.account, []).append(line)
		for name, account in accounts.items():
			opening = _sum_openings([openings[name]] if name in openings else [])
			moves = by_account.get(name) or []
			if not moves and not opening[0] and not opening[1]:
				continue  # an account nothing has ever touched has no ledger
			heading = " ".join(
				filter(None, [cstr(account.account_number), cstr(account.account_name) or name])
			)
			data.extend(build_ledger(heading, filters.from_date, opening, moves))
		subject = filters.get("account") or _("All Accounts")

	message = "<div style='line-height:1.5'><b style='font-size:15px'>{0}</b><br>{1}</div>".format(
		frappe.utils.escape_html(cstr(filters.company).upper()),
		frappe.utils.escape_html(
			_("Ledger Of {0} from {1} To {2}").format(
				subject, formatdate(filters.from_date, "dd-MM-yy"), formatdate(filters.to_date, "dd-MM-yy")
			)
		),
	)
	return get_columns(filters), data, message


def get_columns(filters):
	currency = frappe.get_cached_value("Company", filters.company, "default_currency")
	return [
		{"label": _("Date"), "fieldname": "posting_date", "fieldtype": "Date", "width": 95},
		{"label": _("VCh Name"), "fieldname": "voucher_name", "fieldtype": "Data", "width": 120},
		{
			"label": _("VCh No"),
			"fieldname": "voucher_no",
			"fieldtype": "Dynamic Link",
			"options": "voucher_type",
			"width": 160,
		},
		{"label": _("Description"), "fieldname": "description", "fieldtype": "Data", "width": 300},
		{
			"label": _("Debit"),
			"fieldname": "debit",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 125,
		},
		{
			"label": _("Credit"),
			"fieldname": "credit",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 125,
		},
		# the figure and its side are two cells so the figure stays a number
		# in Excel; read together they are the old software's "338851.00 Dr"
		{
			"label": _("Balance"),
			"fieldname": "balance",
			"fieldtype": "Currency",
			"options": "currency",
			"width": 130,
		},
		{"label": _("Dr/Cr"), "fieldname": "side", "fieldtype": "Data", "width": 60},
		{"fieldname": "voucher_type", "fieldtype": "Data", "hidden": 1},
		{"fieldname": "currency", "fieldtype": "Data", "hidden": 1, "default": currency},
	]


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
		fields=["name", "account_number", "account_name", "report_type"],
		order_by="lft",
	)
	return {row.name: row for row in rows}


def _year_start(filters):
	from erpnext.accounts.utils import get_fiscal_year

	try:
		return getdate(get_fiscal_year(filters.from_date, company=filters.company)[1])
	except Exception:
		# no financial year covers From Date: nothing was closed off, so the
		# income and expense accounts carry whatever came before
		return None


def _party_condition(filters):
	parts = []
	if filters.get("party_type"):
		parts.append("and gl.party_type = %(party_type)s")
	if filters.get("party"):
		parts.append("and gl.party = %(party)s")
	return " ".join(parts)


def _party_values(filters):
	return {key: filters[key] for key in ("party_type", "party") if filters.get(key)}


def get_openings(filters, accounts):
	"""Debit and credit before the period, per account."""
	if not accounts:
		return {}
	rows = frappe.db.sql(
		"""
		select gl.account, sum(gl.debit) as debit, sum(gl.credit) as credit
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
			"year_start": _year_start(filters),
			**_party_values(filters),
		},
		as_dict=True,
	)
	return {row.account: row for row in rows}


def _sum_openings(rows):
	rows = list(rows)
	return (sum(flt(r.get("debit")) for r in rows), sum(flt(r.get("credit")) for r in rows))


def get_lines(filters, accounts):
	"""One row per voucher, in date order, with the office's name for it and
	a description.

	With a party chosen the accounts are read together, so a voucher is one
	line however many of the party's accounts it touched; otherwise it is one
	line in each account's ledger.
	"""
	if not accounts:
		return []
	together = bool(filters.get("party"))
	account_column = "min(gl.account)" if together else "gl.account"
	group_by = "gl.posting_date, gl.voucher_type, gl.voucher_no" + ("" if together else ", gl.account")
	rows = frappe.db.sql(
		"""
		select {account_column} as account, gl.posting_date, gl.voucher_type, gl.voucher_no,
		       min(gl.party_type) as party_type, min(gl.party) as party,
		       count(distinct gl.party) as parties,
		       sum(gl.debit) as debit, sum(gl.credit) as credit,
		       min(gl.remarks) as remarks, min(gl.creation) as entered
		from `tabGL Entry` gl
		where gl.company = %(company)s and gl.is_cancelled = 0
		  and gl.account in %(accounts)s
		  and gl.posting_date between %(from_date)s and %(to_date)s
		  and ifnull(gl.is_opening, 'No') <> 'Yes'
		  {party}
		group by {group_by}
		order by gl.posting_date, entered, gl.voucher_no
		""".format(account_column=account_column, group_by=group_by, party=_party_condition(filters)),
		{
			"company": filters.company,
			"accounts": list(accounts),
			"from_date": filters.from_date,
			"to_date": filters.to_date,
			**_party_values(filters),
		},
		as_dict=True,
	)
	describe(rows, with_party=not together)
	return rows


def _fetch(doctype, names, fields):
	if not names:
		return {}
	return {
		row.name: row
		for row in frappe.get_all(doctype, filters={"name": ["in", list(names)]}, fields=["name", *fields])
	}


def _short_account(account):
	"""'1201 - Federal-Bank Account - CA' reads as 'FEDERAL-BANK ACCOUNT'."""
	if not account:
		return ""
	return cstr(frappe.get_cached_value("Account", account, "account_name") or account).upper()


def _party_name(party_type, party):
	field = PARTY_NAME_FIELD.get(party_type)
	if not (field and party):
		return party or ""
	return frappe.db.get_value(party_type, party, field) or party


def describe(rows, with_party=True):
	"""Give each line the office's name for its voucher, and a description:

	- a purchase: the supplier's bill number and its date ("Dt.22-04-26")
	- a receipt or payment: the bank or cash account the money moved through
	- a journal: what was written on it
	- and, in an account's ledger, whose line it is
	"""

	def names_of(doctype):
		return {r.voucher_no for r in rows if r.voucher_type == doctype}

	sales = _fetch("Sales Invoice", names_of("Sales Invoice"), ["is_return"])
	purchases = _fetch(
		"Purchase Invoice", names_of("Purchase Invoice"), ["is_return", "bill_no", "bill_date"]
	)
	payments = _fetch("Payment Entry", names_of("Payment Entry"), ["payment_type", "paid_from", "paid_to"])

	parties = {}
	if with_party:
		for party_type, field in PARTY_NAME_FIELD.items():
			wanted = {r.party for r in rows if r.party_type == party_type and r.party and r.parties == 1}
			if not wanted:
				continue
			for name, label in frappe.get_all(
				party_type, filters={"name": ["in", list(wanted)]}, fields=["name", field], as_list=True
			):
				parties[(party_type, name)] = label

	for row in rows:
		voucher_type, is_return, parts = row.voucher_type, False, []
		if voucher_type == "Sales Invoice":
			is_return = bool((sales.get(row.voucher_no) or {}).get("is_return"))
		elif voucher_type == "Purchase Invoice":
			bill = purchases.get(row.voucher_no) or frappe._dict()
			is_return = bool(bill.get("is_return"))
			if bill.get("bill_no"):
				parts.append(cstr(bill.bill_no))
			if bill.get("bill_date"):
				parts.append("Dt." + formatdate(bill.bill_date, "dd-MM-yy"))
		elif voucher_type == "Payment Entry":
			payment = payments.get(row.voucher_no) or frappe._dict()
			receive = payment.get("payment_type") == "Receive"
			row.voucher_name = {"Receive": "Receipt", "Pay": "Payment"}.get(
				payment.get("payment_type"), "Transfer"
			)
			parts.append(_short_account(payment.get("paid_to") if receive else payment.get("paid_from")))
		else:
			remarks = " ".join(cstr(row.get("remarks")).split())
			if remarks and remarks.lower() != "no remarks":
				parts.append(remarks[:120])

		if not row.get("voucher_name"):
			names = VOUCHER_NAMES.get(voucher_type)
			row.voucher_name = names[1 if is_return else 0] if names else voucher_type

		party = parties.get((row.party_type, row.party)) if with_party and row.parties == 1 else None
		if party:
			parts.insert(0, party)
		row.description = " · ".join(p for p in parts if p)


def build_ledger(heading, from_date, opening, lines):
	"""Lay one ledger out the old software's way.

	Pure: takes an opening (debit, credit) and the lines, so the arithmetic
	and the layout rules can be tested without a ledger. `heading` is the
	account's name when ledgers follow one another; a party's ledger has none.
	"""
	balance = flt(opening[0]) - flt(opening[1])
	open_debit, open_credit = (balance, 0.0) if balance > 0 else (0.0, -balance)
	data = []
	if heading:
		data.append({"description": heading, "bold": 1})

	# the balance brought forward, on its own side
	data.append(
		{
			"posting_date": from_date,
			"description": OPENING,
			"debit": open_debit or None,
			"credit": open_credit or None,
		}
	)

	total_debit, total_credit = open_debit, open_credit
	last_date, last_name = None, None
	for line in lines:
		debit, credit = flt(line.debit), flt(line.credit)
		balance += debit - credit
		total_debit += debit
		total_credit += credit
		date = getdate(line.posting_date)
		name = line.get("voucher_name") or line.voucher_type
		new_day = date != last_date
		data.append(
			{
				# printed once, blank on the rows under it that share it
				"posting_date": date if new_day else None,
				"voucher_name": name if (new_day or name != last_name) else None,
				"voucher_type": line.voucher_type,
				"voucher_no": line.voucher_no,
				"description": line.get("description") or "",
				"debit": debit or None,
				"credit": credit or None,
				"balance": abs(balance),
				"side": _side(balance),
			}
		)
		last_date, last_name = date, name

	data.append(
		{
			"description": CLOSING,
			"debit": total_debit,
			"credit": total_credit,
			"balance": abs(balance),
			"side": _side(balance),
			"bold": 1,
		}
	)
	if heading:
		data.append({})  # a blank line between one ledger and the next
	return data


def _side(balance):
	if abs(balance) < 0.005:
		return ""
	return "Dr" if balance > 0 else "Cr"
