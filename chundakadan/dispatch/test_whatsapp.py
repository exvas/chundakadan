"""The customer is told their goods have left -- at a number that can be told."""

from urllib.parse import parse_qs, urlparse

import frappe
from frappe.tests.utils import FrappeTestCase

from chundakadan.dispatch import constants as C
from chundakadan.dispatch import whatsapp as wa


def _log(**values):
	base = dict(
		customer_name="KURIKKAL INTERIO- MANJERI",
		company="Chundakadan Agencies",
		sales_invoice="SI-CA-26-3361",
		transporter_name="VRL LOGISTICS",
		vehicle_no="KL 10 AB 1234",
		lr_no="LR-778",
		driver_name=None,
		expected_delivery_date="2026-12-17",
		contact_mobile="9037888229",
	)
	base.update(values)
	return frappe._dict(base)


class TestTheNumber(FrappeTestCase):
	"""Shapes taken from the live Address and Customer records."""

	def test_a_plain_mobile(self):
		self.assertEqual(wa.whatsapp_number("9037888229"), "919037888229")

	def test_spaces_inside_it(self):
		self.assertEqual(wa.whatsapp_number("80895 78761"), "918089578761")
		self.assertEqual(wa.whatsapp_number("9037 4601 89"), "919037460189")

	def test_a_country_code_or_a_leading_zero(self):
		for raw in ("+91 98463 20254", "919846320254", "09846320254", "+91-9846320254"):
			self.assertEqual(wa.whatsapp_number(raw), "919846320254", raw)

	def test_a_landline_is_not_a_whatsapp_number(self):
		"""'0480 2961 288' is a shop's landline; sending there reaches nobody."""
		self.assertIsNone(wa.whatsapp_number("0480 2961 288"))
		self.assertIsNone(wa.whatsapp_number("04832766123"))

	def test_two_numbers_in_the_field_gives_the_first_mobile(self):
		self.assertEqual(wa.whatsapp_number("9037888229, 9061779861"), "919037888229")
		self.assertEqual(wa.whatsapp_number("0480 2961 288 / 9061779861"), "919061779861")

	def test_nothing_usable_is_none(self):
		for raw in (None, "", "   ", "N/A", "12345", "5037888229"):
			self.assertIsNone(wa.whatsapp_number(raw), raw)


class TestTheMessage(FrappeTestCase):
	def test_it_says_who_what_and_how_it_is_coming(self):
		message = wa.dispatch_message(_log())
		for part in (
			"Dear KURIKKAL INTERIO- MANJERI,",
			"dispatched from Chundakadan Agencies",
			"Invoice: SI-CA-26-3361",
			"Transporter: VRL LOGISTICS",
			"Vehicle No: KL 10 AB 1234",
			"LR No: LR-778",
			"Expected delivery: 17-12-2026",
		):
			self.assertIn(part, message)

	def test_a_missing_detail_leaves_no_empty_line(self):
		message = wa.dispatch_message(_log(lr_no=None, vehicle_no="  ", expected_delivery_date=None))
		self.assertNotIn("LR No", message)
		self.assertNotIn("Vehicle No", message)
		self.assertNotIn("Expected delivery", message)
		self.assertNotIn("Driver", message)
		self.assertIn("Transporter: VRL LOGISTICS", message)


class TestTheLink(FrappeTestCase):
	def setUp(self):
		"""A log of our own, written straight to the table: a bench with no
		dispatch on it would otherwise skip every test here, and the status
		rules and the invoice link are not what these are about."""
		frappe.set_user("Administrator")
		self.doc = frappe.get_doc(
			{
				"doctype": "Dispatch Log",
				"sales_invoice": "_TEST-WA-INVOICE",
				"company": C.COMPANY,
				"customer_name": "_Test WhatsApp Customer",
				"dispatch_status": C.PENDING,
			}
		)
		self.doc.name = "_TEST-WA-LOG"
		frappe.db.delete("Dispatch Log", {"name": self.doc.name})
		self.doc.db_insert()

	def _set(self, **values):
		self.doc.db_set(values, update_modified=False)

	def test_a_dispatched_log_gets_a_link_to_the_customer(self):
		self._set(dispatch_status=C.DISPATCHED, contact_mobile="80895 78761")
		out = wa.whatsapp_link(self.doc.name)
		url = urlparse(out["url"])
		self.assertEqual((url.netloc, url.path), ("wa.me", "/918089578761"))
		self.assertEqual(parse_qs(url.query)["text"][0], out["message"])
		self.assertIn(self.doc.sales_invoice, out["message"])

	def test_a_landline_gets_a_reason_and_no_link(self):
		self._set(dispatch_status=C.DISPATCHED, contact_mobile="0480 2961 288")
		out = wa.whatsapp_link(self.doc.name)
		self.assertIsNone(out["url"])
		self.assertIn("0480 2961 288", out["reason"])

	def test_no_number_at_all_says_so(self):
		self._set(dispatch_status=C.DISPATCHED, contact_mobile="")
		out = wa.whatsapp_link(self.doc.name)
		self.assertIsNone(out["url"])
		self.assertIn("No phone number", out["reason"])

	def test_a_pending_invoice_is_not_announced(self):
		self._set(dispatch_status=C.PENDING, contact_mobile="9037888229")
		with self.assertRaises(frappe.ValidationError):
			wa.whatsapp_link(self.doc.name)

	def test_opening_it_is_recorded(self):
		self._set(dispatch_status=C.DISPATCHED, customer_notified_on=None, customer_notified_by=None)
		wa.mark_notified(self.doc.name)
		self.doc.reload()
		self.assertIsNotNone(self.doc.customer_notified_on)
		self.assertEqual(self.doc.customer_notified_by, "Administrator")
