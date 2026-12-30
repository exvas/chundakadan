"""Items from stock sent to a customer on a display board, or coming back.

Send: refused for an item the customer still has, unless "Send even though
the customer already has it" is ticked with a reason. Return: no more than
the customer holds. Submit moves the stock with a Material Transfer (store ->
Display Boards on a send, the reverse on a return); ERPNext's own check stops
it when the store does not have the stock, and so does this document, so
nothing goes negative even where negative stock is allowed.
"""

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt

from chundakadan.display_tracking import board_stock as bs


class DisplayBoardEntry(Document):
	def validate(self):
		self._default_warehouses()
		self._check_rows()
		if self.entry_type == bs.SEND:
			self._refuse_what_they_already_have()
		else:
			self._refuse_more_than_held()
		self._refuse_short_stock()

	def before_submit(self):
		# validate() has just run again (Frappe runs it on submit too), so the
		# holdings were re-checked against anything submitted since the draft
		held = bs.held_by(self.customer, self._item_codes())
		for row in self.items:
			row.held_before = flt(held.get(row.item_code, {}).get("held"))
			row.stock_before = bs.actual_qty(row.item_code, self.from_warehouse)
			row.stock_after = row.stock_before - flt(row.qty)

	def on_submit(self):
		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Transfer",
				"purpose": "Material Transfer",
				"company": self.company,
				"posting_date": self.posting_date,
				"set_posting_time": 1,
				"from_warehouse": self.from_warehouse,
				"to_warehouse": self.to_warehouse,
				"remarks": _("{0} for {1} ({2})").format(
					self.entry_type, self.customer_name or self.customer, self.name
				),
				"items": [
					{
						"item_code": row.item_code,
						"qty": row.qty,
						"s_warehouse": self.from_warehouse,
						"t_warehouse": self.to_warehouse,
					}
					for row in self.items
				],
			}
		)
		se.insert(ignore_permissions=True)
		se.submit()
		self.db_set("stock_entry", se.name)

	def before_cancel(self):
		# a send cannot be undone once some of it has come back
		if self.entry_type != bs.SEND:
			return
		after = bs.holdings(bs.entry_rows(self.customer, self._item_codes(), exclude=self.name))
		for (_cust, item), h in after.items():
			if h["held"] < 0:
				frappe.throw(
					_(
						"Cannot cancel: {0} of {1} has already come back against this send. Cancel the return first."
					).format(
						frappe.bold(frappe.format(-h["held"], {"fieldtype": "Float"})), frappe.bold(item)
					),
					title=_("Already Returned"),
				)

	def on_cancel(self):
		if self.stock_entry and frappe.db.get_value("Stock Entry", self.stock_entry, "docstatus") == 1:
			frappe.get_doc("Stock Entry", self.stock_entry).cancel()

	# -- helpers ---------------------------------------------------------
	def _item_codes(self):
		return list({row.item_code for row in self.items if row.item_code})

	def _default_warehouses(self):
		store = bs.store_warehouse(self.company)
		display = bs.display_warehouse(self.company)
		if self.entry_type == bs.SEND:
			self.from_warehouse = self.from_warehouse or store
			self.to_warehouse = display or self.to_warehouse
		else:
			self.from_warehouse = display or self.from_warehouse
			self.to_warehouse = self.to_warehouse or store
		if not self.from_warehouse or not self.to_warehouse:
			frappe.throw(_("Set the From and To Warehouse."))
		if self.from_warehouse == self.to_warehouse:
			frappe.throw(_("From and To Warehouse must differ."))

	def _check_rows(self):
		seen = set()
		for row in self.items:
			if flt(row.qty) <= 0:
				frappe.throw(_("Row {0}: quantity must be more than zero.").format(row.idx))
			if row.item_code in seen:
				frappe.throw(
					_("Row {0}: {1} is entered twice. Put the total on one row.").format(
						row.idx, row.item_code
					)
				)
			seen.add(row.item_code)

	def _refuse_what_they_already_have(self):
		held = bs.held_by(self.customer, self._item_codes(), exclude=self.name)
		if not held:
			return
		if self.send_again:
			if not (self.send_again_reason or "").strip():
				frappe.throw(_("Give the reason for sending again."))
			return
		lines = [
			bs.describe_holding(
				self.customer_name or self.customer,
				f"{row.item_code}: {row.item_name or ''}",
				held[row.item_code],
			)
			for row in self.items
			if row.item_code in held
		]
		frappe.throw(
			"<br>".join(lines)
			+ "<br><br>"
			+ _(
				"Do not send it again. If the customer really needs another, tick "
				"<b>Send even though the customer already has it</b> and give the reason."
			),
			title=_("Already With the Customer"),
		)

	def _refuse_short_stock(self):
		# never negative stock: checked here as well, so it holds even where
		# Stock Settings allows negative stock
		for row in self.items:
			have = bs.actual_qty(row.item_code, self.from_warehouse)
			if flt(row.qty) > have:
				frappe.throw(
					_("Row {0}: only {1} of {2} in {3}; cannot move {4}.").format(
						row.idx,
						frappe.format(have, {"fieldtype": "Float"}),
						frappe.bold(row.item_code),
						frappe.bold(self.from_warehouse),
						frappe.format(row.qty, {"fieldtype": "Float"}),
					),
					title=_("Not Enough Stock"),
				)

	def _refuse_more_than_held(self):
		held = bs.held_by(self.customer, self._item_codes(), exclude=self.name)
		for row in self.items:
			has = flt(held.get(row.item_code, {}).get("held"))
			if flt(row.qty) > has:
				frappe.throw(
					_("Row {0}: {1} has only {2} of {3} on boards; cannot take back {4}.").format(
						row.idx,
						frappe.bold(self.customer_name or self.customer),
						frappe.format(has, {"fieldtype": "Float"}),
						frappe.bold(row.item_code),
						frappe.format(row.qty, {"fieldtype": "Float"}),
					),
					title=_("More Than the Customer Has"),
				)
