# Copyright (c) 2026, Chundakadan and contributors
"""Which boards each dealer is holding right now.

One row per board, read off the unit: a board that has come back to the
warehouse is no longer the dealer's and drops off the list. Its history
stays on the unit's movements.
"""

import frappe
from frappe import _
from frappe.utils import date_diff, getdate, today

from chundakadan.display_tracking.models import WITH_DEALER


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return get_columns(), get_data(filters)


def get_columns():
	return [
		{"label": _("Dealer"), "fieldname": "customer", "fieldtype": "Link", "options": "Customer", "width": 110},
		{"label": _("Dealer Name"), "fieldname": "customer_name", "fieldtype": "Data", "width": 220},
		{"label": _("Territory"), "fieldname": "territory", "fieldtype": "Link", "options": "Territory", "width": 120},
		{
			"label": _("Display Unit"),
			"fieldname": "display_unit",
			"fieldtype": "Link",
			"options": "Display Unit",
			"width": 150,
		},
		{
			"label": _("Display Type"),
			"fieldname": "display_type",
			"fieldtype": "Link",
			"options": "Display Type",
			"width": 140,
		},
		{"label": _("Brand"), "fieldname": "brand", "fieldtype": "Link", "options": "Brand", "width": 120},
		{"label": _("Size / Model"), "fieldname": "size_model", "fieldtype": "Data", "width": 140},
		{"label": _("Given On"), "fieldname": "delivery_date", "fieldtype": "Date", "width": 105},
		{"label": _("Days Out"), "fieldname": "days_out", "fieldtype": "Int", "width": 90},
		{"label": _("Return Due"), "fieldname": "expected_return_date", "fieldtype": "Date", "width": 105},
		{"label": _("Overdue Days"), "fieldname": "overdue_days", "fieldtype": "Int", "width": 110},
	]


def get_data(filters):
	conditions = {
		"is_active": 1,
		"current_status": ["in", WITH_DEALER],
		"current_customer": ["is", "set"],
	}
	if filters.get("customer"):
		conditions["current_customer"] = filters.customer
	for key in ("display_type", "brand"):
		if filters.get(key):
			conditions[key] = filters[key]

	units = frappe.get_all(
		"Display Unit",
		filters=conditions,
		fields=[
			"name as display_unit",
			"current_customer as customer",
			"display_type",
			"brand",
			"size_model",
			"delivery_date",
			"expected_return_date",
		],
	)
	if not units:
		return []

	dealers = {
		c.name: c
		for c in frappe.get_all(
			"Customer",
			filters={"name": ["in", list({u.customer for u in units})]},
			fields=["name", "customer_name", "territory"],
		)
	}
	rows = []
	for unit in units:
		dealer = dealers.get(unit.customer) or frappe._dict()
		if filters.get("territory") and dealer.get("territory") != filters.territory:
			continue
		unit.customer_name = dealer.get("customer_name")
		unit.territory = dealer.get("territory")
		unit.days_out = date_diff(today(), unit.delivery_date) if unit.delivery_date else None
		overdue = date_diff(today(), unit.expected_return_date) if unit.expected_return_date else 0
		unit.overdue_days = overdue if overdue > 0 else 0
		rows.append(unit)

	rows.sort(key=lambda r: (r.customer_name or "", getdate(r.delivery_date) if r.delivery_date else getdate(today())))
	return rows
