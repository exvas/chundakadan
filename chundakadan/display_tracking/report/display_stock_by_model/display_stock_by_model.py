# Copyright (c) 2026, Chundakadan and contributors
"""How many boards of each model there are, and where they are.

Counted off the units themselves -- each Display Unit carries the status
its last movement left it in -- so this is what is true now, not a total of
ins and outs that a cancelled movement could leave wrong.

Available is what can be issued today: in the warehouse, or returned to it.
"""

import frappe
from frappe import _

from chundakadan.display_tracking.models import model_key

#: column -> the statuses that land in it. Every status is in exactly one,
#: so the columns add up to Total.
BUCKETS = {
	"available": ("In Warehouse", "Returned"),
	"reserved": ("Reserved",),
	"with_dealers": ("Installed at Customer",),
	"in_transit": ("In Transit",),
	"under_repair": ("Under Repair",),
	"damaged_missing": ("Damaged", "Missing"),
	"at_supplier": ("At Supplier", "Returned to Supplier", "", None),
}

LABELS = {
	"available": _("Available"),
	"reserved": _("Reserved"),
	"with_dealers": _("With Dealers"),
	"in_transit": _("In Transit"),
	"under_repair": _("Under Repair"),
	"damaged_missing": _("Damaged / Missing"),
	"at_supplier": _("At Supplier"),
}


def execute(filters=None):
	filters = frappe._dict(filters or {})
	return get_columns(), get_data(filters)


def get_columns():
	columns = [
		{
			"label": _("Display Type"),
			"fieldname": "display_type",
			"fieldtype": "Link",
			"options": "Display Type",
			"width": 160,
		},
		{"label": _("Brand"), "fieldname": "brand", "fieldtype": "Link", "options": "Brand", "width": 130},
		{"label": _("Size / Model"), "fieldname": "size_model", "fieldtype": "Data", "width": 160},
		{"label": _("Total"), "fieldname": "total", "fieldtype": "Int", "width": 80},
	]
	for fieldname in BUCKETS:
		columns.append({"label": LABELS[fieldname], "fieldname": fieldname, "fieldtype": "Int", "width": 115})
	return columns


def _bucket_of(status):
	for fieldname, statuses in BUCKETS.items():
		if status in statuses:
			return fieldname
	return "at_supplier"


def get_data(filters):
	conditions = {"is_active": 1}
	for key in ("display_type", "brand", "supplier"):
		if filters.get(key):
			conditions[key] = filters[key]

	rows = {}
	for unit in frappe.get_all(
		"Display Unit",
		filters=conditions,
		fields=["display_type", "brand", "size_model", "current_status"],
	):
		# one row per model however its Size/Model was typed
		key = model_key(unit.display_type, unit.brand, unit.size_model)
		row = rows.get(key)
		if not row:
			row = rows[key] = {
				"display_type": unit.display_type,
				"brand": unit.brand,
				"size_model": " ".join((unit.size_model or "").split()),
				"total": 0,
				**{fieldname: 0 for fieldname in BUCKETS},
			}
		row["total"] += 1
		row[_bucket_of(unit.current_status)] += 1

	return sorted(rows.values(), key=lambda r: (r["display_type"] or "", r["brand"] or "", r["size_model"]))
