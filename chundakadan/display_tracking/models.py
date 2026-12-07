"""What counts as "the same model" of display board.

A Display Type is a category -- Display Rack, Cooler, Display Stand -- so
two racks are not thereby the same model. The model is the type, the brand
and the Size/Model written on the unit, taken together.

Size/Model is typed by hand, so the comparison ignores case and spacing:
"ACP 4x8" and " acp  4X8" are one board, and a guard that thought otherwise
would guard nothing.
"""

import frappe
from frappe import _

#: a unit in one of these is physically with a dealer
WITH_DEALER = ("Installed at Customer",)

#: movements that put a unit into a dealer's hands
ISSUING_MOVEMENTS = ("Install at Customer", "Transfer")


def _norm(value) -> str:
	return " ".join(str(value or "").split()).casefold()


def model_key(display_type, brand=None, size_model=None) -> tuple[str, str, str]:
	return (_norm(display_type), _norm(brand), _norm(size_model))


def model_label(display_type, brand=None, size_model=None) -> str:
	return " / ".join(str(part).strip() for part in (display_type, brand, size_model) if part)


def unit_already_with(customer: str, unit) -> str | None:
	"""Another unit of this unit's model that the dealer is holding now.

	Only what they hold today counts: once a board has come back, the dealer
	may be given another.
	"""
	wanted = model_key(unit.display_type, unit.brand, unit.size_model)
	held = frappe.get_all(
		"Display Unit",
		filters={
			"current_customer": customer,
			"current_status": ["in", WITH_DEALER],
			"display_type": unit.display_type,
			"name": ["!=", unit.name],
		},
		fields=["name", "display_type", "brand", "size_model"],
	)
	for other in held:
		if model_key(other.display_type, other.brand, other.size_model) == wanted:
			return other.name
	return None


def refuse_duplicate_issue(movement, unit):
	"""A dealer gets one board of a model. Called before a movement that
	hands a unit to a dealer is accepted."""
	if movement.movement_type not in ISSUING_MOVEMENTS or not movement.customer:
		return
	existing = unit_already_with(movement.customer, unit)
	if not existing:
		return
	frappe.throw(
		_(
			"{0} already has a {1}: {2}. A dealer is given one board of a model -- "
			"take that one back first, or issue a different model."
		).format(
			frappe.bold(frappe.db.get_value("Customer", movement.customer, "customer_name") or movement.customer),
			frappe.bold(model_label(unit.display_type, unit.brand, unit.size_model)),
			frappe.utils.get_link_to_form("Display Unit", existing),
		),
		title=_("Already Issued"),
	)
