"""A customer's ledger, for the people who collect from them.

What the office reads on the desk as the party ledger: every voucher that
moved the customer's account, a running balance, and what was owed before
the period began.

Read off the General Ledger, not off invoices. An invoice list misses money
received and never put against an invoice (197 customers and 49 lakh of it
when this was written), and the ledger is the figure the customer is shown,
so it is the only one worth putting in a salesman's hand.

One row per voucher. A receipt against five invoices is five GL rows and one
thing that happened; it is shown as the one.
"""

import frappe
from frappe import _
from frappe.utils import add_months, flt, getdate, today

#: a customer is a salesman's own when they are on its Sales Team, or have
#: billed it. The second half matters: some 750 customers have no Sales Team
#: at all, and a salesman who invoices one every week would otherwise be
#: refused its ledger.
OWNED_SQL = """(
	exists (select 1 from `tabSales Team` st
	         where st.parent = c.name and st.parenttype = 'Customer'
	           and st.sales_person = %(sales_person)s)
	or exists (select 1 from `tabSales Invoice` si
	            where si.customer = c.name and si.docstatus = 1
	              and si.custom_sales_person = %(sales_person)s)
)"""

PARTY_GL = "gl.party_type = 'Customer' and gl.is_cancelled = 0 and gl.company = %(company)s"


def owns(sales_person: str | None, customer: str) -> bool:
	if not sales_person or not customer:
		return False
	return bool(
		frappe.db.sql(
			f"select 1 from `tabCustomer` c where c.name = %(customer)s and {OWNED_SQL} limit 1",
			{"customer": customer, "sales_person": sales_person},
		)
	)


def customers(company: str, sales_person: str | None = None, search: str | None = None, limit: int = 2000):
	"""Customers with their ledger balance, biggest debt first.

	`sales_person` None means everybody's -- for a manager who sees all.
	"""
	conditions = ["c.disabled = 0"]
	values = {"company": company, "limit": int(limit)}
	if sales_person:
		conditions.append(OWNED_SQL)
		values["sales_person"] = sales_person
	if search and search.strip():
		conditions.append("(c.customer_name like %(search)s or c.name like %(search)s)")
		values["search"] = f"%{search.strip()}%"

	return frappe.db.sql(
		f"""
		select c.name as customer, c.customer_name, c.territory,
		       coalesce(bal.balance, 0) as balance
		from `tabCustomer` c
		left join (
			select gl.party, sum(gl.debit) - sum(gl.credit) as balance
			from `tabGL Entry` gl
			where {PARTY_GL}
			group by gl.party
		) bal on bal.party = c.name
		where {" and ".join(conditions)}
		order by coalesce(bal.balance, 0) desc, c.customer_name
		limit %(limit)s
		""",
		values,
		as_dict=True,
	)


def ledger(customer: str, company: str, from_date=None, to_date=None):
	"""Opening balance, the vouchers in the period with a running balance,
	and the closing balance."""
	to_date = getdate(to_date or today())
	from_date = getdate(from_date or add_months(to_date, -3))
	if from_date > to_date:
		frappe.throw(_("From Date cannot be after To Date"))

	values = {"customer": customer, "company": company, "from_date": from_date, "to_date": to_date}
	opening = flt(
		frappe.db.sql(
			f"""select sum(gl.debit) - sum(gl.credit) from `tabGL Entry` gl
			    where {PARTY_GL} and gl.party = %(customer)s and gl.posting_date < %(from_date)s""",
			values,
		)[0][0]
	)

	vouchers = frappe.db.sql(
		f"""
		select gl.posting_date, gl.voucher_type, gl.voucher_no,
		       sum(gl.debit) as debit, sum(gl.credit) as credit,
		       min(gl.creation) as entered
		from `tabGL Entry` gl
		where {PARTY_GL} and gl.party = %(customer)s
		  and gl.posting_date between %(from_date)s and %(to_date)s
		group by gl.posting_date, gl.voucher_type, gl.voucher_no
		order by gl.posting_date, entered, gl.voucher_no
		""",
		values,
		as_dict=True,
	)

	balance = opening
	entries = []
	for row in vouchers:
		# a voucher that debits and credits the customer alike moved nothing
		debit, credit = flt(row.debit), flt(row.credit)
		net = debit - credit
		balance += net
		entries.append(
			{
				"posting_date": row.posting_date,
				"voucher_type": row.voucher_type,
				"voucher_no": row.voucher_no,
				"debit": net if net > 0 else 0,
				"credit": -net if net < 0 else 0,
				"balance": balance,
			}
		)

	name, territory = frappe.db.get_value("Customer", customer, ["customer_name", "territory"]) or (
		None,
		None,
	)
	return {
		"customer": customer,
		"customer_name": name,
		"territory": territory,
		"from_date": from_date,
		"to_date": to_date,
		"opening": opening,
		"total_debit": sum(e["debit"] for e in entries),
		"total_credit": sum(e["credit"] for e in entries),
		"closing": balance,
		"entries": entries,
	}
