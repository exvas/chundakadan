// What the customer already has on boards, shown as soon as the customer is
// chosen, and a warning the moment an item they already have is added.

frappe.ui.form.on("Display Board Entry", {
	setup(frm) {
		frm.set_query("item_code", "items", () => ({ filters: { disabled: 0, is_stock_item: 1 } }));
	},
	refresh(frm) {
		show_holdings(frm);
		if (frm.doc.docstatus === 1 && frm.doc.stock_entry) {
			const moved = (frm.doc.items || [])
				.map((r) => `${frappe.utils.escape_html(r.item_code)}: ${r.qty}`)
				.join(", ");
			frm.set_intro(
				__("Stock moved {0} → {1} ({2}). Stock Entry {3}.", [
					frm.doc.from_warehouse,
					frm.doc.to_warehouse,
					moved,
					`<a href="/app/stock-entry/${frm.doc.stock_entry}">${frm.doc.stock_entry}</a>`,
				]),
				"blue"
			);
		}
		if (!frm.is_new() && frm.doc.customer) {
			frm.add_custom_button(__("Customer's Boards"), () =>
				frappe.set_route("query-report", "Display Boards with Customers", { customer: frm.doc.customer })
			);
		}
	},
	customer(frm) {
		show_holdings(frm);
	},
	entry_type(frm) {
		frm.set_value("from_warehouse", "");
		frm.set_value("to_warehouse", "");
	},
});

frappe.ui.form.on("Display Board Entry Item", {
	item_code(frm, cdt, cdn) {
		const row = locals[cdt][cdn];
		if (!row.item_code || frm.doc.entry_type !== "Send to Customer") return;
		const h = (frm._holdings || []).find((x) => x.item_code === row.item_code);
		if (!h) return;
		frappe.msgprint({
			title: __("Already With the Customer"),
			indicator: "orange",
			message: __("{0} already has {1} of {2}, sent on {3}. Do not send it again.", [
				frappe.utils.escape_html(frm.doc.customer_name || frm.doc.customer),
				h.held,
				frappe.utils.escape_html(`${h.item_code}: ${h.item_name}`),
				frappe.datetime.str_to_user(h.since),
			]),
		});
	},
});

function show_holdings(frm) {
	const field = frm.get_field("with_customer_html");
	if (!frm.doc.customer) {
		frm._holdings = [];
		field.$wrapper.html("");
		return;
	}
	frappe
		.call("chundakadan.display_tracking.board_stock.customer_holdings", { customer: frm.doc.customer })
		.then((r) => {
			const rows = r.message || [];
			frm._holdings = rows;
			if (!rows.length) {
				field.$wrapper.html(
					`<div class="text-muted">${__("This customer has no display board items now.")}</div>`
				);
				return;
			}
			const esc = frappe.utils.escape_html;
			const body = rows
				.map(
					(h) => `<tr>
						<td>${esc(h.item_code)}</td><td>${esc(h.item_name)}</td>
						<td class="text-right">${h.held}</td>
						<td>${frappe.datetime.str_to_user(h.since)}</td>
						<td>${h.last_returned ? frappe.datetime.str_to_user(h.last_returned) : ""}</td>
					</tr>`
				)
				.join("");
			field.$wrapper.html(`
				<div class="alert alert-warning" style="margin-bottom:8px">
					${__("{0} already has these items on display boards.", [esc(frm.doc.customer_name || frm.doc.customer)])}
				</div>
				<table class="table table-bordered table-condensed">
					<thead><tr><th>${__("Item")}</th><th>${__("Item Name")}</th>
					<th class="text-right">${__("With Customer")}</th><th>${__("Sent On")}</th>
					<th>${__("Last Returned")}</th></tr></thead>
					<tbody>${body}</tbody>
				</table>`);
		});
}
