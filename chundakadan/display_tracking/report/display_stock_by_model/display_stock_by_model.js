// Copyright (c) 2026, Chundakadan and contributors
frappe.query_reports["Display Stock by Model"] = {
	filters: [
		{ fieldname: "display_type", label: __("Display Type"), fieldtype: "Link", options: "Display Type" },
		{ fieldname: "brand", label: __("Brand"), fieldtype: "Link", options: "Brand" },
		{ fieldname: "supplier", label: __("Supplier"), fieldtype: "Link", options: "Supplier" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "available" && data && data.available === 0) {
			// nothing of this model left to give out
			value = `<span style="color: var(--red-500)">${value}</span>`;
		}
		return value;
	},
};
