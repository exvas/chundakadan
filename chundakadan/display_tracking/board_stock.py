"""Stock items sent to customers on display boards, and what each customer holds.

The office takes items out of stock, fits them on a board and sends the board
to a customer. A Display Board Entry records that ("Send to Customer") and
the board coming back ("Return from Customer"). On submit it moves the stock
with a Material Transfer between the store and a Display Boards warehouse, so
items on boards leave saleable stock but stay on the books.

What a customer holds is sent minus returned, per item, over submitted
entries. :func:`holdings` works that out from plain rows so it can be tested
without a database.
"""

from collections import OrderedDict

import frappe
from frappe import _
from frappe.utils import flt, getdate

SEND = "Send to Customer"
RETURN = "Return from Customer"

DISPLAY_WAREHOUSE_NAME = "Display Boards"


def holdings(rows):
	"""Per (customer, item_code): sent, returned, held now, and dates.

	``rows`` are entry lines in the order they happened, each with customer,
	item_code, entry_type, qty, posting_date and entry (the document name).

	``since`` is the date the current holding began: the first send after the
	customer last held none. After a full return it is cleared, so a later
	send starts a new holding.
	"""
	out = OrderedDict()
	for row in rows:
		key = (row["customer"], row["item_code"])
		h = out.get(key)
		if h is None:
			h = out[key] = {
				"customer": row["customer"],
				"item_code": row["item_code"],
				"sent": 0.0,
				"returned": 0.0,
				"held": 0.0,
				"since": None,
				"last_sent": None,
				"last_returned": None,
				"last_entry": None,
			}
		qty = flt(row["qty"])
		date = getdate(row["posting_date"])
		if row["entry_type"] == SEND:
			if h["held"] <= 0:
				h["since"] = date
			h["sent"] += qty
			h["held"] += qty
			h["last_sent"] = date
		else:
			h["returned"] += qty
			h["held"] -= qty
			h["last_returned"] = date
			if h["held"] <= 0:
				h["since"] = None
		h["last_entry"] = row.get("entry")
	return out


def entry_rows(customer=None, item_codes=None, exclude=None, company=None):
	"""Lines of submitted entries, oldest first."""
	conditions = ["e.docstatus = 1"]
	values = {}
	if customer:
		conditions.append("e.customer = %(customer)s")
		values["customer"] = customer
	if item_codes:
		conditions.append("i.item_code in %(items)s")
		values["items"] = tuple(item_codes)
	if exclude:
		conditions.append("e.name != %(exclude)s")
		values["exclude"] = exclude
	if company:
		conditions.append("e.company = %(company)s")
		values["company"] = company
	return frappe.db.sql(
		f"""
		select e.name as entry, e.customer, e.entry_type, e.posting_date,
			i.item_code, i.qty
		from `tabDisplay Board Entry` e
		join `tabDisplay Board Entry Item` i on i.parent = e.name
			and i.parenttype = 'Display Board Entry'
		where {" and ".join(conditions)}
		order by e.posting_date, e.creation, i.idx
		""",
		values,
		as_dict=True,
	)


def held_by(customer, item_codes=None, exclude=None):
	"""item_code -> holding, for what the customer has now (held > 0)."""
	return {
		item: h
		for (_cust, item), h in holdings(entry_rows(customer, item_codes, exclude)).items()
		if h["held"] > 0
	}


@frappe.whitelist()
def customer_holdings(customer):
	"""What the customer has on boards now, for the form's panel."""
	frappe.has_permission("Display Board Entry", "read", throw=True)
	if not customer:
		return []
	names = item_names([item for item in held_by(customer)])
	return [
		{
			"item_code": item,
			"item_name": names.get(item) or item,
			"held": h["held"],
			"since": h["since"],
			"last_sent": h["last_sent"],
			"last_returned": h["last_returned"],
			"last_entry": h["last_entry"],
		}
		for item, h in held_by(customer).items()
	]


def item_names(codes):
	if not codes:
		return {}
	return dict(
		frappe.get_all(
			"Item", filters={"name": ["in", list(codes)]}, fields=["name", "item_name"], as_list=True
		)
	)


# -- warehouses ---------------------------------------------------------------


def store_warehouse(company):
	from chundakadan.doc_events.sales_invoice import COMPANY_STORE_WAREHOUSE

	wh = COMPANY_STORE_WAREHOUSE.get(company)
	return wh if wh and frappe.db.exists("Warehouse", wh) else None


def display_warehouse(company):
	abbr = frappe.get_cached_value("Company", company, "abbr")
	name = f"{DISPLAY_WAREHOUSE_NAME} - {abbr}"
	return name if frappe.db.exists("Warehouse", name) else None


def ensure_display_warehouses():
	"""after_migrate: one Display Boards warehouse per company, next to its store."""
	for company, abbr in frappe.get_all("Company", fields=["name", "abbr"], as_list=True):
		if frappe.db.exists("Warehouse", f"{DISPLAY_WAREHOUSE_NAME} - {abbr}"):
			continue
		store = store_warehouse(company)
		parent = frappe.db.get_value("Warehouse", store, "parent_warehouse") if store else None
		if not parent:
			parent = frappe.db.get_value(
				"Warehouse", {"company": company, "is_group": 1}, "name", order_by="lft"
			)
		if not parent:
			continue
		frappe.get_doc(
			{
				"doctype": "Warehouse",
				"warehouse_name": DISPLAY_WAREHOUSE_NAME,
				"company": company,
				"parent_warehouse": parent,
			}
		).insert(ignore_permissions=True)


def actual_qty(item_code, warehouse):
	return flt(frappe.db.get_value("Bin", {"item_code": item_code, "warehouse": warehouse}, "actual_qty"))


def describe_holding(customer_name, item_label, h):
	return _("{0} already has {1} of {2} — sent on {3}.").format(
		frappe.bold(customer_name),
		frappe.bold(frappe.format(h["held"], {"fieldtype": "Float"})),
		frappe.bold(item_label),
		frappe.bold(frappe.format(h["since"], {"fieldtype": "Date"})),
	)
