"""Stock items sent to customers on display boards.

The office asked: warn before sending an item the customer already has,
show per customer what was sent, how many and when, show what came back,
and show the stock that went out for it.
"""

import frappe
from frappe.tests.utils import FrappeTestCase
from frappe.utils import add_days, getdate, today

from chundakadan.display_tracking import board_stock as bs
from chundakadan.display_tracking.report.display_boards_with_customers import (
	display_boards_with_customers as report,
)

COMPANY = "Chundakadan Agencies"
STORE = "Stores - CA"
DISPLAY = "Display Boards - CA"


def line(entry_type, qty, date, item="A", customer="C1", entry="E"):
	return {
		"customer": customer,
		"item_code": item,
		"entry_type": entry_type,
		"qty": qty,
		"posting_date": date,
		"entry": entry,
	}


class TestHoldings(FrappeTestCase):
	"""The arithmetic, without a database."""

	def test_sent_less_returned_is_what_they_hold(self):
		h = bs.holdings([line(bs.SEND, 3, "2026-12-01"), line(bs.RETURN, 1, "2026-12-10")])[("C1", "A")]
		self.assertEqual((h["sent"], h["returned"], h["held"]), (3, 1, 2))
		self.assertEqual(h["since"], getdate("2026-12-01"))
		self.assertEqual(h["last_returned"], getdate("2026-12-10"))

	def test_after_a_full_return_a_new_send_starts_a_new_holding(self):
		h = bs.holdings(
			[
				line(bs.SEND, 2, "2026-11-01"),
				line(bs.RETURN, 2, "2026-11-20"),
				line(bs.SEND, 1, "2026-12-05"),
			]
		)[("C1", "A")]
		self.assertEqual(h["held"], 1)
		self.assertEqual(h["since"], getdate("2026-12-05"), "sent-on is the date of the board they have now")

	def test_full_return_clears_the_sent_on_date(self):
		h = bs.holdings([line(bs.SEND, 2, "2026-11-01"), line(bs.RETURN, 2, "2026-11-20")])[("C1", "A")]
		self.assertEqual(h["held"], 0)
		self.assertIsNone(h["since"])

	def test_customers_and_items_are_kept_apart(self):
		out = bs.holdings(
			[
				line(bs.SEND, 1, "2026-12-01", item="A", customer="C1"),
				line(bs.SEND, 5, "2026-12-01", item="B", customer="C1"),
				line(bs.SEND, 2, "2026-12-01", item="A", customer="C2"),
			]
		)
		self.assertEqual(out[("C1", "A")]["held"], 1)
		self.assertEqual(out[("C1", "B")]["held"], 5)
		self.assertEqual(out[("C2", "A")]["held"], 2)


class TestDisplayBoardEntry(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		if not frappe.db.exists("Warehouse", STORE) or not frappe.db.exists("Warehouse", DISPLAY):
			bs.ensure_display_warehouses()
		self.customer = self._customer("_Test Board Customer A")
		self.other = self._customer("_Test Board Customer B")
		self.item = self._item("_TEST-BOARD-ITEM-1")
		self.item2 = self._item("_TEST-BOARD-ITEM-2")
		for name in frappe.get_all(
			"Display Board Entry", filters={"customer": ["in", [self.customer, self.other]]}, pluck="name"
		):
			frappe.db.delete("Display Board Entry Item", {"parent": name})
			frappe.db.delete("Display Board Entry", {"name": name})
		self._stock(self.item, 10)
		self._stock(self.item2, 10)

	# -- fixtures --------------------------------------------------------
	def _customer(self, customer_name):
		name = frappe.db.get_value("Customer", {"customer_name": customer_name}, "name")
		if name:
			return name
		doc = frappe.get_doc(
			{
				"doctype": "Customer",
				"customer_name": customer_name,
				"customer_group": frappe.db.get_value("Customer Group", {"is_group": 0}, "name"),
				"territory": frappe.db.get_value("Territory", {"is_group": 0}, "name"),
			}
		)
		doc.flags.ignore_mandatory = True
		doc.flags.ignore_validate = True
		return doc.insert().name

	def _item(self, code):
		if not frappe.db.exists("Item", code):
			doc = frappe.get_doc(
				{
					"doctype": "Item",
					"item_code": code,
					"item_name": code.title(),
					"item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
					"stock_uom": "Nos",
					"is_stock_item": 1,
					"valuation_rate": 100,
					"brand": frappe.db.get_value("Brand", {}, "name"),
				}
			)
			doc.flags.ignore_mandatory = True
			doc.flags.ignore_validate = True
			doc.insert()
		return code

	def _stock(self, item, qty):
		"""Bring the store to exactly ``qty``."""
		have = bs.actual_qty(item, STORE)
		if have == qty:
			return
		se = frappe.get_doc(
			{
				"doctype": "Stock Entry",
				"stock_entry_type": "Material Receipt" if qty > have else "Material Issue",
				"company": COMPANY,
				"items": [
					{
						"item_code": item,
						"qty": abs(qty - have),
						"basic_rate": 100,
						"t_warehouse" if qty > have else "s_warehouse": STORE,
						"conversion_factor": 1,
					}
				],
			}
		)
		se.insert()
		se.submit()

	def _entry(self, entry_type=bs.SEND, items=None, customer=None, submit=True, **kw):
		doc = frappe.get_doc(
			{
				"doctype": "Display Board Entry",
				"entry_type": entry_type,
				"company": COMPANY,
				"customer": customer or self.customer,
				"posting_date": kw.pop("posting_date", today()),
				"items": [{"item_code": code, "qty": qty} for code, qty in (items or [(self.item, 2)])],
				**kw,
			}
		)
		doc.insert()
		if submit:
			doc.submit()
		return doc

	# -- sending ---------------------------------------------------------
	def test_sending_moves_the_stock_out_of_the_store(self):
		doc = self._entry(items=[(self.item, 2)])
		self.assertEqual(doc.from_warehouse, STORE)
		self.assertEqual(doc.to_warehouse, DISPLAY)
		self.assertTrue(doc.stock_entry)
		self.assertEqual(frappe.db.get_value("Stock Entry", doc.stock_entry, "docstatus"), 1)
		self.assertEqual(bs.actual_qty(self.item, STORE), 8)
		row = doc.items[0]
		self.assertEqual(
			(row.stock_before, row.stock_after), (10, 8), "the form shows the stock that went out"
		)

	def test_an_item_the_customer_already_has_is_refused(self):
		self._entry(items=[(self.item, 1)], posting_date=add_days(today(), -3))
		with self.assertRaises(frappe.ValidationError) as caught:
			self._entry(items=[(self.item, 1)])
		self.assertIn("already has", str(caught.exception))
		self.assertEqual(bs.actual_qty(self.item, STORE), 9, "nothing moved for the refused send")

	def test_another_item_or_another_customer_is_fine(self):
		self._entry(items=[(self.item, 1)])
		self._entry(items=[(self.item2, 1)])
		self._entry(items=[(self.item, 1)], customer=self.other)

	def test_sending_again_needs_the_tick_and_a_reason(self):
		self._entry(items=[(self.item, 1)])
		with self.assertRaises(frappe.ValidationError):
			self._entry(items=[(self.item, 1)], send_again=1, send_again_reason="")
		doc = self._entry(items=[(self.item, 1)], send_again=1, send_again_reason="second showroom")
		self.assertEqual(doc.items[0].held_before, 1)

	def test_cannot_send_more_than_the_store_has(self):
		with self.assertRaises(frappe.ValidationError):
			self._entry(items=[(self.item, 50)])
		self.assertEqual(bs.actual_qty(self.item, STORE), 10, "never negative")

	# -- returns ---------------------------------------------------------
	def test_a_return_puts_the_stock_back_and_the_item_may_be_sent_again(self):
		self._entry(items=[(self.item, 2)])
		self._entry(bs.RETURN, items=[(self.item, 2)])
		self.assertEqual(bs.actual_qty(self.item, STORE), 10)
		self.assertEqual(bs.held_by(self.customer), {})
		self._entry(items=[(self.item, 1)])

	def test_cannot_take_back_more_than_the_customer_has(self):
		self._entry(items=[(self.item, 1)])
		with self.assertRaises(frappe.ValidationError):
			self._entry(bs.RETURN, items=[(self.item, 2)])

	def test_cancelling_a_send_puts_the_stock_back(self):
		doc = self._entry(items=[(self.item, 3)])
		doc.cancel()
		self.assertEqual(frappe.db.get_value("Stock Entry", doc.stock_entry, "docstatus"), 2)
		self.assertEqual(bs.actual_qty(self.item, STORE), 10)

	def test_a_send_with_a_return_against_it_cannot_be_cancelled(self):
		doc = self._entry(items=[(self.item, 2)])
		self._entry(bs.RETURN, items=[(self.item, 2)])
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc("Display Board Entry", doc.name).cancel()

	# -- the panel and the report ----------------------------------------
	def test_the_form_panel_lists_what_the_customer_has(self):
		self._entry(items=[(self.item, 2), (self.item2, 1)])
		self._entry(bs.RETURN, items=[(self.item2, 1)])
		rows = bs.customer_holdings(self.customer)
		self.assertEqual([(r["item_code"], r["held"]) for r in rows], [(self.item, 2)])

	def test_report_shows_sent_returned_and_with_customer(self):
		self._entry(items=[(self.item, 2), (self.item2, 1)], posting_date=add_days(today(), -5))
		self._entry(bs.RETURN, items=[(self.item2, 1)])
		_cols, rows = report.execute({"customer": self.customer})
		self.assertEqual(
			[(r["item_code"], r["held"], r["status"]) for r in rows], [(self.item, 2, "With Customer")]
		)

		_cols, rows = report.execute({"customer": self.customer, "show_returned": 1})
		back = next(r for r in rows if r["item_code"] == self.item2)
		self.assertEqual(
			(back["sent"], back["returned"], back["held"], back["status"]), (1, 1, 0, "Returned")
		)
		self.assertEqual(back["last_returned"], getdate(today()))
		self.assertEqual(back["customer_name"], "_Test Board Customer A")
