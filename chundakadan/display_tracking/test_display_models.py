"""One model of board per dealer, the stock of each model, and who holds what."""

import frappe
from frappe.tests.utils import FrappeTestCase

from chundakadan.display_tracking import models
from chundakadan.display_tracking.report.display_boards_by_dealer import display_boards_by_dealer as by_dealer
from chundakadan.display_tracking.report.display_stock_by_model import display_stock_by_model as stock

SUPPLIER = "_Test Display Supplier"
RACK = "_Test Display Rack"
TYPE = "_Test Board"


class DisplayCase(FrappeTestCase):
	def setUp(self):
		frappe.set_user("Administrator")
		if not frappe.db.exists("Display Type", TYPE):
			frappe.get_doc({"doctype": "Display Type", "type_name": TYPE}).insert()
		self.supplier = frappe.db.get_value("Supplier", {"supplier_name": SUPPLIER}, "name") or (
			frappe.get_doc(
				{
					"doctype": "Supplier",
					"supplier_name": SUPPLIER,
					"supplier_group": frappe.db.get_value("Supplier Group", {"is_group": 0}, "name"),
				}
			)
			.insert()
			.name
		)
		self.rack = frappe.db.get_value("Warehouse Rack", {"rack_name": RACK}, "name") or (
			frappe.get_doc({"doctype": "Warehouse Rack", "rack_name": RACK}).insert().name
		)
		self.dealer = self._customer("_Test Display Dealer A")
		self.other_dealer = self._customer("_Test Display Dealer B")
		# units from other tests would be counted in the stock figures
		for name in frappe.get_all("Display Unit", filters={"display_type": TYPE}, pluck="name"):
			frappe.db.delete("Display Movement", {"display_unit": name})
			frappe.db.delete("Display Unit", {"name": name})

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
		return doc.insert().name

	def _unit(self, size_model="ACP 4x8", received=True):
		unit = frappe.get_doc(
			{
				"doctype": "Display Unit",
				"supplier": self.supplier,
				"display_type": TYPE,
				"size_model": size_model,
			}
		).insert()
		if received:
			self._move(unit, "Receive at Warehouse", to_location_type="Warehouse", to_location=self.rack)
		return unit

	def _move(self, unit, movement_type, **values):
		doc = frappe.get_doc(
			{
				"doctype": "Display Movement",
				"display_unit": unit.name,
				"movement_type": movement_type,
				**values,
			}
		)
		doc.insert()
		doc.submit()
		return doc

	def _issue(self, unit, dealer):
		return self._move(
			unit,
			"Install at Customer",
			customer=dealer,
			expected_return_date="2027-12-31",
			to_location_type="Customer",
			to_location=dealer,
		)


class TestWhatAModelIs(DisplayCase):
	def test_spacing_and_case_do_not_make_a_new_model(self):
		"""Size/Model is typed by hand; "ACP 4x8" and "acp  4X8 " are the
		same board, and a guard that thought otherwise would guard nothing."""
		self.assertEqual(models.model_key(TYPE, None, "ACP 4x8"), models.model_key(TYPE, "", " acp  4X8 "))

	def test_a_different_size_is_a_different_model(self):
		self.assertNotEqual(models.model_key(TYPE, None, "ACP 4x8"), models.model_key(TYPE, None, "ACP 3x6"))

	def test_a_different_type_is_a_different_model(self):
		self.assertNotEqual(models.model_key(TYPE, None, "X"), models.model_key("Cooler", None, "X"))


class TestOneModelPerDealer(DisplayCase):
	def test_the_first_board_goes_out(self):
		unit = self._unit()
		self._issue(unit, self.dealer)
		self.assertEqual(frappe.db.get_value("Display Unit", unit.name, "current_customer"), self.dealer)

	def test_a_second_of_the_same_model_is_refused(self):
		first, second = self._unit(), self._unit()
		self._issue(first, self.dealer)
		with self.assertRaises(frappe.ValidationError) as caught:
			self._issue(second, self.dealer)
		self.assertIn(first.name, str(caught.exception), "say which board they already hold")

	def test_typing_the_model_differently_does_not_get_round_it(self):
		first, second = self._unit("ACP 4x8"), self._unit(" acp  4X8")
		self._issue(first, self.dealer)
		with self.assertRaises(frappe.ValidationError):
			self._issue(second, self.dealer)

	def test_a_different_model_is_fine(self):
		self._issue(self._unit("ACP 4x8"), self.dealer)
		self._issue(self._unit("ACP 3x6"), self.dealer)

	def test_the_same_model_to_another_dealer_is_fine(self):
		self._issue(self._unit(), self.dealer)
		self._issue(self._unit(), self.other_dealer)

	def test_once_it_comes_back_they_can_have_another(self):
		first, second = self._unit(), self._unit()
		self._issue(first, self.dealer)
		self._move(first, "Return to Warehouse", to_location_type="Warehouse", to_location=self.rack)
		self._issue(second, self.dealer)

	def test_a_transfer_between_dealers_is_checked_too(self):
		held, moving = self._unit(), self._unit()
		self._issue(held, self.dealer)
		self._issue(moving, self.other_dealer)
		with self.assertRaises(frappe.ValidationError):
			self._move(
				moving,
				"Transfer",
				customer=self.dealer,
				expected_return_date="2027-12-31",
				to_location_type="Customer",
				to_location=self.dealer,
			)


class TestStockByModel(DisplayCase):
	def _row(self):
		rows = [r for r in stock.execute({"display_type": TYPE})[1] if r["size_model"] == "ACP 4x8"]
		self.assertEqual(len(rows), 1)
		return rows[0]

	def test_it_counts_what_is_on_the_shelf_and_what_is_out(self):
		self._unit()
		self._unit()
		self._issue(self._unit(), self.dealer)
		row = self._row()
		self.assertEqual(row["total"], 3)
		self.assertEqual(row["available"], 2)
		self.assertEqual(row["with_dealers"], 1)

	def test_one_not_yet_received_is_not_available(self):
		self._unit(received=False)
		row = self._row()
		self.assertEqual(row["available"], 0)
		self.assertEqual(row["at_supplier"], 1)

	def test_a_returned_board_is_available_again(self):
		unit = self._unit()
		self._issue(unit, self.dealer)
		self._move(unit, "Return to Warehouse", to_location_type="Warehouse", to_location=self.rack)
		self.assertEqual(self._row()["available"], 1)

	def test_differently_typed_models_are_one_row(self):
		self._unit("ACP 4x8")
		self._unit(" acp  4X8")
		rows = stock.execute({"display_type": TYPE})[1]
		self.assertEqual(len(rows), 1)
		self.assertEqual(rows[0]["total"], 2)

	def test_the_buckets_add_up_to_the_total(self):
		self._unit()
		self._unit(received=False)
		self._issue(self._unit(), self.dealer)
		row = self._row()
		parts = sum(row[c] for c in stock.BUCKETS)
		self.assertEqual(parts, row["total"])


class TestBoardsByDealer(DisplayCase):
	def test_it_lists_what_a_dealer_holds(self):
		unit = self._unit()
		self._issue(unit, self.dealer)
		rows = by_dealer.execute({"customer": self.dealer})[1]
		self.assertEqual([r["display_unit"] for r in rows], [unit.name])
		self.assertEqual(rows[0]["customer"], self.dealer)
		self.assertEqual(rows[0]["size_model"], "ACP 4x8")

	def test_a_board_still_in_the_warehouse_is_not_listed(self):
		self._unit()
		self.assertEqual(by_dealer.execute({"customer": self.dealer})[1], [])

	def test_a_returned_board_drops_off(self):
		unit = self._unit()
		self._issue(unit, self.dealer)
		self._move(unit, "Return to Warehouse", to_location_type="Warehouse", to_location=self.rack)
		self.assertEqual(by_dealer.execute({"customer": self.dealer})[1], [])

	def test_without_a_filter_it_covers_every_dealer(self):
		self._issue(self._unit("ACP 4x8"), self.dealer)
		self._issue(self._unit("ACP 4x8"), self.other_dealer)
		dealers = {r["customer"] for r in by_dealer.execute({"display_type": TYPE})[1]}
		self.assertEqual(dealers, {self.dealer, self.other_dealer})
