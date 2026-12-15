"""Telling the customer their goods have left.

The dispatcher presses a button and WhatsApp opens with the message already
written to the customer's number; they press send. Nothing is sent by the
server: that needs Meta's Business API, an approved template and a charge per
message, and at some fifty dispatches a day a tap each is the cheaper start.
What the message says and who it goes to are decided here, in one place, so
moving to automatic sending later replaces only the last step.

A number is used only if it is an Indian mobile. Many shops are on record
with a landline ("0480 2961 288"), which has no WhatsApp; those are named as
such, not silently skipped, so the office knows who was not told.
"""

import re
from urllib.parse import quote

import frappe
from frappe import _
from frappe.utils import cstr, formatdate, now_datetime

from chundakadan.dispatch import constants as C


def whatsapp_number(raw) -> str | None:
	"""'91XXXXXXXXXX' for the first Indian mobile in the text, else None.

	The field holds whatever was typed: spaces, a +91 or a leading 0, and
	sometimes two numbers. Ten digits starting 6 to 9 is a mobile; anything
	else is a landline or a typing mistake.
	"""
	for chunk in re.split(r"[,/;|]|\s{2,}|\bor\b", cstr(raw)):
		digits = re.sub(r"\D", "", chunk)
		if len(digits) == 12 and digits.startswith("91"):
			digits = digits[2:]
		elif len(digits) == 11 and digits.startswith("0"):
			digits = digits[1:]
		if len(digits) == 10 and digits[0] in "6789":
			return "91" + digits
	return None


def dispatch_message(log) -> str:
	"""What the customer is told. A line whose detail is missing is left out,
	so a dispatch without an LR number does not read "LR No: "."""
	lines = [
		_("Dear {0},").format(cstr(log.customer_name) or _("Customer")),
		_("Your order has been dispatched from {0}.").format(cstr(log.company) or C.COMPANY),
		"",
	]
	details = [
		(_("Invoice"), log.sales_invoice),
		(_("Transporter"), log.transporter_name),
		(_("Vehicle No"), log.vehicle_no),
		(_("LR No"), log.lr_no),
		(_("Driver"), log.driver_name),
		(
			_("Expected delivery"),
			formatdate(log.expected_delivery_date, "dd-MM-yyyy") if log.expected_delivery_date else None,
		),
	]
	lines += [f"{label}: {value}" for label, value in details if cstr(value).strip()]
	lines += ["", _("Thank you.")]
	return "\n".join(lines)


@frappe.whitelist()
def whatsapp_link(log):
	"""The link that opens WhatsApp to this customer with the message written,
	or why there is none."""
	doc = frappe.get_doc("Dispatch Log", log)
	doc.check_permission("read")
	if doc.dispatch_status not in (C.DISPATCHED, C.DELIVERED, C.NOT_DELIVERED):
		frappe.throw(_("{0} has not been dispatched yet.").format(doc.sales_invoice))

	number = whatsapp_number(doc.contact_mobile)
	if not number:
		return {
			"url": None,
			"reason": _('No mobile number for {0}: "{1}" is not a mobile.').format(
				doc.customer_name or doc.customer, doc.contact_mobile
			)
			if cstr(doc.contact_mobile).strip()
			else _("No phone number on record for {0}.").format(doc.customer_name or doc.customer),
		}
	message = dispatch_message(doc)
	return {
		"url": f"https://wa.me/{number}?text={quote(message)}",
		"number": number,
		"message": message,
		"notified_on": doc.get("customer_notified_on"),
	}


@frappe.whitelist(methods=["POST"])
def mark_notified(log):
	"""Note that the message was opened for sending, and by whom.

	The server cannot see whether send was pressed, so this records the
	opening -- enough to show which dispatches have been dealt with and to
	stop a customer being messaged twice.
	"""
	doc = frappe.get_doc("Dispatch Log", log)
	doc.check_permission("write")
	doc.db_set(
		{"customer_notified_on": now_datetime(), "customer_notified_by": frappe.session.user},
		update_modified=False,
	)
	return {"name": doc.name, "customer_notified_on": doc.customer_notified_on}
