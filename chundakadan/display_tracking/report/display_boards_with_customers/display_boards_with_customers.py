"""Items sent to customers on display boards: how many, when, and what came back.

One row per customer and item. "With Customer" is sent minus returned; a row
whose items have all come back says Returned, and is shown only when asked.
"""

import frappe
from frappe import _

from chundakadan.display_tracking import board_stock as bs


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return columns(), data(filters)


def columns():
	return [
		{
			"label": _("Customer"),
			"fieldname": "customer",
			"fieldtype": "Link",
			"options": "Customer",
			"width": 110,
		},
		{"label": _("Customer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 200},
		{"label": _("Item"), "fieldname": "item_code", "fieldtype": "Link", "options": "Item", "width": 110},
		{"label": _("Item Name"), "fieldname": "item_name", "fieldtype": "Data", "width": 240},
		{"label": _("Sent Qty"), "fieldname": "sent", "fieldtype": "Float", "width": 90},
		{"label": _("Sent On"), "fieldname": "since", "fieldtype": "Date", "width": 100},
		{"label": _("Last Sent"), "fieldname": "last_sent", "fieldtype": "Date", "width": 100},
		{"label": _("Returned Qty"), "fieldname": "returned", "fieldtype": "Float", "width": 100},
		{"label": _("Returned On"), "fieldname": "last_returned", "fieldtype": "Date", "width": 100},
		{"label": _("With Customer"), "fieldname": "held", "fieldtype": "Float", "width": 110},
		{"label": _("Status"), "fieldname": "status", "fieldtype": "Data", "width": 120},
		{
			"label": _("Last Entry"),
			"fieldname": "last_entry",
			"fieldtype": "Link",
			"options": "Display Board Entry",
			"width": 130,
		},
	]


def data(filters):
	rows = bs.entry_rows(
		customer=filters.get("customer"),
		item_codes=[filters.item_code] if filters.get("item_code") else None,
		company=filters.get("company"),
	)
	held = bs.holdings(rows)
	out = []
	for h in held.values():
		h = dict(h)
		h["status"] = _("With Customer") if h["held"] > 0 else _("Returned")
		if h["held"] <= 0 and not filters.get("show_returned"):
			continue
		out.append(h)
	if not out:
		return out
	names = bs.item_names({h["item_code"] for h in out})
	customers = dict(
		frappe.get_all(
			"Customer",
			filters={"name": ["in", list({h["customer"] for h in out})]},
			fields=["name", "customer_name"],
			as_list=True,
		)
	)
	for h in out:
		h["item_name"] = names.get(h["item_code"])
		h["customer_name"] = customers.get(h["customer"])
	out.sort(key=lambda h: ((h["customer_name"] or "").casefold(), h["item_code"]))
	return out
