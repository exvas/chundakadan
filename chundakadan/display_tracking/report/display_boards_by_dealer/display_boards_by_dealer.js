// Copyright (c) 2026, Chundakadan and contributors
frappe.query_reports["Display Boards by Dealer"] = {
	filters: [
		{ fieldname: "customer", label: __("Dealer"), fieldtype: "Link", options: "Customer" },
		{ fieldname: "territory", label: __("Territory"), fieldtype: "Link", options: "Territory" },
		{ fieldname: "display_type", label: __("Display Type"), fieldtype: "Link", options: "Display Type" },
		{ fieldname: "brand", label: __("Brand"), fieldtype: "Link", options: "Brand" },
	],
	formatter(value, row, column, data, default_formatter) {
		value = default_formatter(value, row, column, data);
		if (column.fieldname === "overdue_days" && data && data.overdue_days > 0) {
			value = `<span style="color: var(--red-500)">${value}</span>`;
		}
		return value;
	},
};
