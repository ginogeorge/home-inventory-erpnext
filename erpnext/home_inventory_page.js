// Home Inventory screen for ERPNext v15: the source of a Custom HTML Block ("root_element" is the block's root).
//
// ADAPTED FROM A WORKING SETUP. Test it on a test site first, and read erpnext/INSTALL.md.
//
// No server code and no app install for the screen itself: it uses ERPNext's own whitelisted calls (client get_list,
// insert, submit, scan_barcode, query_report.run) and the Query Report "Home Stock Detail" (erpnext/home_stock_detail.sql).
// The Identify button also needs the server script in erpnext/server_script_identify.py.
// Stock is posted only after the user presses Confirm. Stock Entry and Stock Reconciliation only: no ledger entries.
// Works in a browser on a PC and on a phone (Add to Home screen).
(function () {
	// ---- the only three lines to edit: your company, its abbreviation, and the root group warehouse ----
	const CO = 'Sample Home';
	const ABBR = 'SH';
	const SUF = ' - ' + ABBR;
	const ROOT = 'House' + SUF;
	const base = n => String(n).endsWith(SUF) ? String(n).slice(0, -SUF.length) : String(n);
	const TOP = [ROOT, 'All Warehouses' + SUF, 'Stores' + SUF, 'Work In Progress' + SUF, 'Finished Goods' + SUF, 'Goods In Transit' + SUF];
	const GROUPS = ['Home Groceries', 'Home Tools', 'Home Power Tools', 'Home Hardware & Fasteners', 'Home Household'];
	const host = document.createElement('div');
	root_element.appendChild(host);
	const $b = $(host).addClass('hinv');
	$b.html(`<style>
		.hinv .tabs button{margin:0 4px 6px 0}.hinv .tabs .on{font-weight:700;background:var(--primary,#2490ef);color:#fff}
		.hinv table{width:100%;font-size:14px}.hinv td,.hinv th{padding:6px 8px;border-bottom:1px solid #ddd;vertical-align:middle}
		.hinv .exp{color:#c00;font-weight:600}.hinv .soon{color:#b60}.hinv input,.hinv select{max-width:100%}
		.hinv .photos img{height:90px;margin:4px;border-radius:4px}.hinv img.th{height:44px;width:44px;object-fit:cover;border-radius:4px;margin-right:8px;vertical-align:middle;background:#f3f3f3}.hinv .bar{margin:8px 0}.hinv .ph{display:inline-block;text-align:center}

	</style>
	<div class="bar"><input id="hi-scan" class="form-control" style="display:inline-block;width:60%" placeholder="Scan or type a barcode, box label or item name, then Enter">
	<button class="btn btn-sm btn-default" id="hi-cam">Scan with camera</button></div>
	<div class="tabs"><button class="btn btn-sm btn-default" data-t="find">Find</button><button class="btn btn-sm btn-default" data-t="box">Box</button>
	<button class="btn btn-sm btn-default" data-t="exp">Expiring</button><button class="btn btn-sm btn-default" data-t="loc">Locations</button></div>
	<div id="hi-main"></div>`);
	const $m = $b.find('#hi-main');
	const S = { boxes: {}, all: {}, box: null, tab: 'box', stock: null, rid: 0 };

	const call = (method, args) => frappe.call({ method, args }).then(r => r.message);
	const list = (doctype, filters, fields, extra) => call('frappe.client.get_list', Object.assign({ doctype, filters, fields, limit_page_length: 2000 }, extra || {}));
	const esc = s => frappe.utils.escape_html(String(s == null ? '' : s));
	const short = (n, p) => { n = base(n); p = base(p || ''); return p && n.startsWith(p + ' ') ? n.slice(p.length + 1) : n; };
	const pathOf = wh => { const parts = []; let cur = wh; while (cur && !TOP.includes(cur) && S.all[cur]) { parts.push(short(cur, S.all[cur].parent_warehouse)); cur = S.all[cur].parent_warehouse; } return parts.reverse().join(' > '); };
	const isGroup = w => !!(S.all[w] && S.all[w].is_group);
	const under = (w, g) => { let c = w; while (c) { if (c === g) return true; c = S.all[c] && S.all[c].parent_warehouse; } return false; };
	const thumb = r => r.image ? `<img class="th" src="${esc(r.image)}" loading="lazy">` : '';
	const ymd = d => d.replace(/-/g, '');
	const today = () => frappe.datetime.get_today();

	async function loadBoxes() {
		const rows = await list('Warehouse', { company: CO, disabled: 0 }, ['name', 'parent_warehouse', 'is_group']);
		S.all = {}; S.boxes = {};
		rows.forEach(r => { S.all[r.name] = r; });
		rows.forEach(r => { if (!r.is_group && !TOP.includes(r.name)) S.boxes[r.name] = pathOf(r.name); });
	}
	async function loadStock(force) {
		if (S.stock && !force) return S.stock;
		const r = await call('frappe.desk.query_report.run', { report_name: 'Home Stock Detail', filters: {} });
		S.stock = r.result.map(x => Array.isArray(x) ? { box: x[0], item: x[1], name: x[2], batch: x[3], expiry: x[4], qty: x[5], image: x[6] } : x);
		return S.stock;
	}
	const boxSelect = (id, sel) => `<select id="${id}" class="form-control" style="display:inline-block;width:auto;max-width:100%">${(isGroup(sel) ? [sel] : []).concat(Object.keys(S.boxes)).sort((a, b) => S.boxes[a].localeCompare(S.boxes[b])).map(k => `<option value="${esc(k)}" ${k === sel ? 'selected' : ''}>${esc(S.boxes[k] || pathOf(k) + ' (everything here)')}</option>`).join('')}</select>`;

	function setTab(t) { S.tab = t; $b.find('.tabs button').removeClass('on').filter(`[data-t=${t}]`).addClass('on'); render(); }
	async function render() {
		S.rid++;
		$m.html('<p class="text-muted">Loading...</p>');
		try { await ({ find: rFind, box: rBox, exp: rExp, loc: rLoc })[S.tab](); } catch (e) { $m.html(`<p class="text-danger">${esc(e.message || e)}</p>`); }
	}

	// ---- Find ----
	async function rFind(q) {
		q = q || S.q || '';
		$m.html(`<input id="hi-q" class="form-control" placeholder="Where is my... (drill, rice)" value="${esc(q)}"><div id="hi-res" class="bar"></div>`);
		const go = async () => {
			const t = $m.find('#hi-q').val().trim(); if (!t) return; S.q = t;
			const st = await loadStock(true);
			const hit = st.filter(r => (r.name + ' ' + r.item).toLowerCase().includes(t.toLowerCase()));
			const inStock = new Set(hit.map(r => r.item));
			const like = '%' + t + '%';
			const items = await list('Item', { item_group: ['like', 'Home %'], disabled: 0 }, ['name', 'item_name', 'image'], { or_filters: [['item_name', 'like', like], ['name', 'like', like]], limit_page_length: 50 });
			const none = items.filter(i => !inStock.has(i.name));
			const btns = i => `<button class="btn btn-xs btn-default" data-a="in" data-i="${i}">+</button> <button class="btn btn-xs btn-default" data-a="out" data-i="${i}">-</button> <button class="btn btn-xs btn-default" data-a="set" data-i="${i}">=</button> <button class="btn btn-xs btn-default" data-a="move" data-i="${i}">Move</button>`;
			$m.find('#hi-res').html(hit.length || none.length ? `<table>${hit.map((r, i) => `<tr><td>${thumb(r)}${esc(r.name)}</td><td>${esc(r.qty)}</td><td>${esc(pathOf(r.box))}</td><td>${esc(r.expiry || '')}</td>
				<td>${btns(i)} <button class="btn btn-xs btn-default" data-edit="${esc(r.item)}">Item</button></td></tr>`).join('')}${none.map(i => `<tr><td>${thumb({ image: i.image })}${esc(i.item_name)}</td><td colspan="3" class="text-muted">not in any box</td>
				<td><button class="btn btn-xs btn-primary" data-put="${esc(i.name)}">Put in a box</button> <button class="btn btn-xs btn-default" data-edit="${esc(i.name)}">Item</button></td></tr>`).join('')}</table>` : '<p>No item with that name.</p>');
			$m.find('button[data-a]').on('click', e => rowDialog(e.currentTarget.dataset.a, hit[+e.currentTarget.dataset.i]));
			$m.find('[data-edit]').on('click', e => itemDialog(e.currentTarget.dataset.edit));
			$m.find('[data-put]').on('click', e => putDialog(e.currentTarget.dataset.put));
		};
		$m.find('#hi-q').on('keydown', e => { if (e.key === 'Enter') go(); }); if (q) go();
	}

	// ---- Box ----
	async function rBox() {
		const my = S.rid;
		if (!S.box || !S.all[S.box]) S.box = Object.keys(S.boxes)[0];
		const grp = isGroup(S.box);
		const st = (await loadStock(true)).filter(r => grp ? under(r.box, S.box) : r.box === S.box);
		const files = await list('File', { attached_to_doctype: 'Warehouse', attached_to_name: S.box, is_folder: 0 }, ['name', 'file_url', 'file_name']);
		if (my !== S.rid) return;
		$m.html(`<div class="bar">${boxSelect('hi-box', S.box)} <button class="btn btn-sm btn-primary" id="hi-add">Add item</button>
			<button class="btn btn-sm btn-default" id="hi-photo">Upload photo</button> <button class="btn btn-sm btn-default" id="hi-pid">Photo &rarr; items</button></div>
			<p class="text-muted">${esc(pathOf(S.box))}</p>
			<table><tr><th>Item</th>${grp ? '<th>Where</th>' : ''}<th>Expiry</th><th>Qty</th><th></th></tr>${st.map((r, i) => `<tr><td>${thumb(r)}${esc(r.name)}</td>${grp ? '<td>' + esc(pathOf(r.box)) + '</td>' : ''}
			<td class="${r.expiry && r.expiry < today() ? 'exp' : ''}">${esc(r.expiry || '')}</td><td>${esc(r.qty)}</td>
			<td><button class="btn btn-xs btn-default" data-a="in" data-i="${i}">+</button> <button class="btn btn-xs btn-default" data-a="out" data-i="${i}">-</button>
			<button class="btn btn-xs btn-default" data-a="set" data-i="${i}">=</button> <button class="btn btn-xs btn-default" data-a="move" data-i="${i}">Move</button> <button class="btn btn-xs btn-default" data-edit="${esc(r.item)}">Item</button></td></tr>`).join('') || '<tr><td colspan=5>Nothing here yet.</td></tr>'}</table>
			<div class="photos">${files.map(f => `<span class="ph"><a href="${esc(f.file_url)}" target="_blank"><img src="${esc(f.file_url)}"></a><br><button class="btn btn-xs btn-default" data-id="${esc(f.file_url)}">Identify</button></span>`).join('')}</div>`);
		$m.find('#hi-box').on('change', e => { S.box = e.target.value; render(); });
		$m.find('#hi-add').on('click', () => addDialog());
		$m.find('#hi-photo').on('click', () => new frappe.ui.FileUploader({ doctype: 'Warehouse', docname: S.box, allow_multiple: true, restrictions: { allowed_file_types: ['image/*'] }, on_success: () => render() }));
		$m.find('#hi-pid').on('click', () => new frappe.ui.FileUploader({ doctype: 'Warehouse', docname: S.box, allow_multiple: false, restrictions: { allowed_file_types: ['image/*'] }, on_success: f => identify(f.file_url, st) }));
		$m.find('[data-id]').on('click', e => identify(e.currentTarget.dataset.id, st));
		$m.find('button[data-a]').on('click', e => { const r = st[+e.currentTarget.dataset.i]; rowDialog(e.currentTarget.dataset.a, r); });
		$m.find('[data-edit]').on('click', e => itemDialog(e.currentTarget.dataset.edit));
	}

	// ---- Expiring ----
	async function rExp() {
		const my = S.rid;
		const days = S.days == null ? 7 : S.days;
		const lim = frappe.datetime.add_days(today(), days);
		const st = (await loadStock(true)).filter(r => r.expiry && r.expiry <= lim).sort((a, b) => a.expiry.localeCompare(b.expiry));
		if (my !== S.rid) return;
		$m.html(`<div class="bar">Expiring within <input id="hi-days" type="number" value="${days}" style="width:70px"> days (expired included)</div>
			<table><tr><th>Item</th><th>Qty</th><th>Where</th><th>Expiry</th></tr>${st.map(r => `<tr><td>${thumb(r)}${esc(r.name)}</td><td>${esc(r.qty)}</td><td>${esc(pathOf(r.box))}</td>
			<td class="${r.expiry < today() ? 'exp' : 'soon'}">${esc(r.expiry)}${r.expiry < today() ? ' (expired)' : ''}</td></tr>`).join('') || '<tr><td colspan=4>Nothing expiring.</td></tr>'}</table>`);
		$m.find('#hi-days').on('change', e => { S.days = +e.target.value || 0; render(); });
	}

	// ---- Locations ----
	async function rLoc() {
		const groups = Object.values(S.all).filter(r => r.is_group && !TOP.includes(r.name));
		$m.html(`<table>${Object.keys(S.boxes).sort((a, b) => S.boxes[a].localeCompare(S.boxes[b])).map(k => `<tr><td>${esc(S.boxes[k])}</td><td><button class="btn btn-xs btn-default" data-b="${esc(k)}">Open</button> <button class="btn btn-xs btn-default" data-mv="${esc(k)}">Move</button></td></tr>`).join('')}</table>
			<div class="bar"><button class="btn btn-sm btn-primary" id="hi-newbox">New box</button> <button class="btn btn-sm btn-default" id="hi-newgrp">New room / rack / level</button></div>`);
		$m.find('[data-b]').on('click', e => { S.box = e.currentTarget.dataset.b; setTab('box'); });
		$m.find('[data-mv]').on('click', e => moveBoxDialog(e.currentTarget.dataset.mv, groups));
		$m.find('#hi-newbox').on('click', () => newLoc(false, groups));
		$m.find('#hi-newgrp').on('click', () => newLoc(true, groups));
	}
	function newLoc(isGroup, groups) {
		const d = new frappe.ui.Dialog({ title: isGroup ? 'New room, rack or level' : 'New box', fields: [
			{ fieldname: 'name', label: isGroup ? 'Name (e.g. Garage, Garage Rack 1, Garage Rack 1 L3)' : 'Box name (e.g. Xmas Lights, B012)', fieldtype: 'Data', reqd: 1 },
			{ fieldname: 'parent', label: 'Inside', fieldtype: 'Select', options: [ROOT].concat(groups.map(g => g.name)).join('\n'), default: ROOT, reqd: 1 }],
			primary_action_label: 'Create', primary_action: async v => {
				if (!/^[A-Za-z0-9][A-Za-z0-9 #._-]{0,39}$/.test(v.name.trim())) return frappe.msgprint('Use 1-40 letters, numbers, spaces, # . _ -');
				if (S.all[v.name.trim() + SUF]) return frappe.msgprint('That name is already used at ' + pathOf(v.name.trim() + SUF));
				await call('frappe.client.insert', { doc: { doctype: 'Warehouse', warehouse_name: v.name.trim(), company: CO, parent_warehouse: v.parent, is_group: isGroup ? 1 : 0 } });
				d.hide(); await loadBoxes(); render(); } }); d.show();
	}
	function moveBoxDialog(box, groups) {
		const d = new frappe.ui.Dialog({ title: 'Move ' + pathOf(box), fields: [{ fieldname: 'parent', label: 'New place', fieldtype: 'Select', options: groups.map(g => g.name).join('\n'), reqd: 1 }],
			primary_action_label: 'Move', primary_action: async v => {
				await call('frappe.client.set_value', { doctype: 'Warehouse', name: box, fieldname: 'parent_warehouse', value: v.parent });
				d.hide(); await loadBoxes(); render(); } }); d.show();
	}

	// ---- Posting (always through a confirm dialog) ----
	async function ensureBatch(item, expiry) {
		const f = await list('Batch', { item, expiry_date: expiry }, ['name']);
		if (f.length) return f[0].name;
		const b = await call('frappe.client.insert', { doc: { doctype: 'Batch', batch_id: `${item}-${ymd(expiry)}`, item, expiry_date: expiry } });
		return b.name;
	}
	function confirmPost(title, summary, doPost) {
		const d = new frappe.ui.Dialog({ title, fields: [{ fieldtype: 'HTML', fieldname: 'h', options: `<p>${summary}</p><p class="text-muted">Nothing is posted until you press Confirm. No ledger entries are made.</p>` }],
			primary_action_label: 'Confirm', primary_action: async () => { d.hide(); try { await doPost(); S.stock = null; await loadBoxes(); frappe.show_alert({ message: 'Done', indicator: 'green' }); render(); } catch (e) { if (e && typeof e.message === 'string') frappe.msgprint(esc(e.message)); } } });
		d.show();
	}
	async function postStock(mode, wh, item, qty, batch) {
		const row = { item_code: item, qty, basic_rate: 0, valuation_rate: 0, allow_zero_valuation_rate: 1 };
		if (batch) { row.batch_no = batch; row.use_serial_batch_fields = 1; }
		let doc;
		if (mode === 'set') { row.warehouse = wh; doc = { doctype: 'Stock Reconciliation', company: CO, purpose: 'Stock Reconciliation', items: [row] }; }
		else { row[mode === 'in' ? 't_warehouse' : 's_warehouse'] = wh; doc = { doctype: 'Stock Entry', company: CO, stock_entry_type: mode === 'in' ? 'Material Receipt' : 'Material Issue', items: [row] }; }
		const ins = await call('frappe.client.insert', { doc });
		await call('frappe.client.submit', { doc: ins });
	}
	// move stock to another box: one Material Transfer, so it cannot end up half done
	function moveDialog(r) {
		const keys = Object.keys(S.boxes).filter(k => k !== r.box).sort((x, y) => S.boxes[x].localeCompare(S.boxes[y]));
		const d = new frappe.ui.Dialog({ title: 'Move ' + r.name, fields: [
			{ fieldname: 'qty', label: 'How many (of ' + r.qty + ')', fieldtype: 'Float', reqd: 1, default: r.qty },
			{ fieldname: 'box', label: 'Move to box', fieldtype: 'Select', options: keys.map(k => ({ label: S.boxes[k], value: k })), reqd: 1 }],
			primary_action_label: 'Review', primary_action: v => { d.hide();
				if (!(v.qty > 0) || v.qty > r.qty) return frappe.msgprint('Enter 1 to ' + r.qty + '.');
				confirmPost('Move ' + r.name, `Move <b>${esc(v.qty)}</b> x ${esc(r.name)}${r.expiry ? ' (expires ' + esc(r.expiry) + ')' : ''}<br>from ${esc(pathOf(r.box))}<br>to ${esc(pathOf(v.box))}.`,
					async () => {
						const row = { item_code: r.item, qty: v.qty, s_warehouse: r.box, t_warehouse: v.box, basic_rate: 0, valuation_rate: 0, allow_zero_valuation_rate: 1 };
						if (r.batch) { row.batch_no = r.batch; row.use_serial_batch_fields = 1; }
						const ins = await call('frappe.client.insert', { doc: { doctype: 'Stock Entry', company: CO, stock_entry_type: 'Material Transfer', items: [row] } });
						await call('frappe.client.submit', { doc: ins });
					}); } }); d.show();
	}
	function rowDialog(a, r) {
		if (a === 'move') return moveDialog(r);
		const verb = { in: 'Put in', out: 'Take out', set: 'Set count of' }[a];
		const d = new frappe.ui.Dialog({ title: `${verb} ${r.name}`, fields: [{ fieldname: 'qty', label: a === 'set' ? 'New count in this box' : 'How many', fieldtype: 'Float', reqd: 1, default: a === 'set' ? r.qty : 1 }],
			primary_action_label: 'Review', primary_action: v => { d.hide();
				if (a === 'out' && v.qty > r.qty) return frappe.msgprint('Only ' + r.qty + ' in this box.');
				confirmPost(`${verb} ${r.name}`, `${verb} <b>${esc(v.qty)}</b> x ${esc(r.name)}${r.expiry ? ' (expires ' + esc(r.expiry) + ')' : ''} in ${esc(pathOf(r.box))}.`,
					() => postStock(a, r.box, r.item, v.qty, r.batch)); } }); d.show();
	}

	// edit an item: name, add a barcode (type, USB scan or camera), change picture
	async function itemDialog(code) {
		const doc = await call('frappe.client.get', { doctype: 'Item', name: code });
		const have = (doc.barcodes || []).map(b => b.barcode);
		const d = new frappe.ui.Dialog({ title: 'Item: ' + doc.item_name, fields: [
			{ fieldname: 'item_name', label: 'Name', fieldtype: 'Data', reqd: 1, default: doc.item_name },
			{ fieldtype: 'HTML', fieldname: 'have', options: `<p>Barcodes now: <b>${have.length ? have.map(esc).join(', ') : 'none'}</b></p>` },
			{ fieldname: 'barcode', label: 'Add a barcode (type it, USB scan, or tap the camera icon)', fieldtype: 'Data', options: 'Barcode' },
			{ fieldname: 'image', label: 'Change picture', fieldtype: 'Attach Image' }],
			primary_action_label: 'Save', primary_action: async v => {
				const bc = (v.barcode || '').trim();
				if (bc && !/^[0-9A-Za-z.\/ -]{3,40}$/.test(bc)) return frappe.msgprint('Barcode: 3-40 letters, numbers, - . /');
				if (bc && have.includes(bc)) return frappe.msgprint('This item already has that barcode.');
				doc.item_name = v.item_name.trim().slice(0, 140);
				if (bc) doc.barcodes = (doc.barcodes || []).concat([{ barcode: bc }]);
				if (v.image) doc.image = v.image;
				await call('frappe.client.save', { doc });
				d.hide(); S.stock = null; frappe.show_alert({ message: 'Saved', indicator: 'green' }); render();
			} }); d.show();
	}
	// item that is in no box yet: pick the box, then the normal Add dialog
	async function putDialog(code) {
		const nm = (await call('frappe.client.get_value', { doctype: 'Item', filters: code, fieldname: 'item_name' })).item_name;
		const keys = Object.keys(S.boxes).sort((a, b) => S.boxes[a].localeCompare(S.boxes[b]));
		const d = new frappe.ui.Dialog({ title: 'Put ' + nm + ' in which box?', fields: [{ fieldname: 'box', label: 'Box', fieldtype: 'Select', options: keys.map(k => ({ label: S.boxes[k], value: k })), reqd: 1 }],
			primary_action_label: 'Next', primary_action: v => { d.hide(); S.box = v.box; addDialog({ item_code: code, item_name: nm }); } }); d.show();
	}

	// product picture from a URL (Open Food Facts) -> private File on the Item + Item.image
	async function attachFromUrl(code, url) {
		const resp = await fetch(url); const blob = await resp.blob();
		if (!resp.ok || !blob.type.startsWith('image/') || blob.size > 5e6) throw new Error('not an image');
		const fd = new FormData(); fd.append('file', blob, code + '.jpg'); fd.append('is_private', 1); fd.append('doctype', 'Item'); fd.append('docname', code); fd.append('fieldname', 'image');
		const r = await (await fetch('/api/method/upload_file', { method: 'POST', headers: { 'X-Frappe-CSRF-Token': frappe.csrf_token }, body: fd, credentials: 'same-origin' })).json();
		await call('frappe.client.set_value', { doctype: 'Item', name: code, fieldname: 'image', value: r.message.file_url });
	}

	// ---- Photo -> items (Identify): the photo goes to Claude through the server method home_inv_identify
	// (installed by home_inv.py install_identify). Nothing is posted until the table is checked and Confirm is pressed.
	const UOMS = ['Nos', 'Box', 'Pair', 'Set'];
	const GKEY = { groceries: 'Home Groceries', tools: 'Home Tools', 'power tools': 'Home Power Tools', hardware: 'Home Hardware & Fasteners', household: 'Home Household' };
	function eanOk(t) { if (!/^\d+$/.test(t) || ![8, 12, 13, 14].includes(t.length)) return !/^\d+$/.test(t); const d = t.split('').map(Number); const c = d.pop(); const s = d.reverse().reduce((a, x, i) => a + x * (i % 2 ? 1 : 3), 0); return (10 - s % 10) % 10 === c; }
	async function photoBits(url) {
		const blob = await (await fetch(url, { credentials: 'same-origin' })).blob();
		const bmp = await createImageBitmap(blob, { imageOrientation: 'from-image' });
		const k = Math.min(1, 1568 / Math.max(bmp.width, bmp.height));
		const cv = document.createElement('canvas'); cv.width = Math.round(bmp.width * k); cv.height = Math.round(bmp.height * k);
		cv.getContext('2d').drawImage(bmp, 0, 0, cv.width, cv.height);
		let codes = [];
		if ('BarcodeDetector' in window) {
			try { const det = new window.BarcodeDetector(); const found = await det.detect(bmp);
				codes = found.filter(c => eanOk(c.rawValue)).map(c => ({ text: c.rawValue, bbox: [c.boundingBox.left, c.boundingBox.top, c.boundingBox.right, c.boundingBox.bottom].map((v, i) => Math.round(v * 1000 / (i % 2 ? bmp.height : bmp.width))) })); } catch (e) { /* no barcode reader on this device */ }
		}
		return { bmp, b64: cv.toDataURL('image/jpeg', 0.85).split(',')[1], codes, w: cv.width, h: cv.height };
	}
	function cropBlob(bmp, bb) {
		const [x0, y0, x1, y1] = (bb || [0, 0, 1000, 1000]).map(v => Math.max(0, Math.min(1000, v)));
		const sx = x0 * bmp.width / 1000, sy = y0 * bmp.height / 1000, sw = Math.max(8, (x1 - x0) * bmp.width / 1000), sh = Math.max(8, (y1 - y0) * bmp.height / 1000);
		const k = Math.min(1, 800 / Math.max(sw, sh)); const cv = document.createElement('canvas'); cv.width = Math.round(sw * k); cv.height = Math.round(sh * k);
		cv.getContext('2d').drawImage(bmp, sx, sy, sw, sh, 0, 0, cv.width, cv.height);
		return new Promise(res => cv.toBlob(b => res({ blob: b, url: URL.createObjectURL(b) }), 'image/jpeg', 0.88));
	}
	async function uploadItemPicture(code, blob) {
		const fd = new FormData(); fd.append('file', blob, code + '.jpg'); fd.append('is_private', 1); fd.append('doctype', 'Item'); fd.append('docname', code); fd.append('fieldname', 'image');
		const r = await (await fetch('/api/method/upload_file', { method: 'POST', headers: { 'X-Frappe-CSRF-Token': frappe.csrf_token }, body: fd, credentials: 'same-origin' })).json();
		await call('frappe.client.set_value', { doctype: 'Item', name: code, fieldname: 'image', value: r.message.file_url });
	}
	async function identify(url, inBox) {
		if (!S.box) return frappe.msgprint('Choose a box first.');
		const box = S.box;
		let p, res; const t0 = Date.now();
		try {
			frappe.dom.freeze('Reading the photo (about 20-60 seconds)...');
			p = await photoBits(url);
			const known = [...new Set((inBox || []).map(r => r.name))];
			res = await call('home_inv_identify', { image: p.b64, known: JSON.stringify(known), barcodes: JSON.stringify(p.codes), width: p.w, height: p.h });
		} catch (e) { frappe.dom.unfreeze(); return; } finally { frappe.dom.unfreeze(); }
		if (!res || !res.lines || !res.lines.length) return frappe.msgprint('No items found in this photo.');
		const lines = [];
		for (const l of res.lines) {
			const name = (l.existing || l.item_name || '').trim().slice(0, 140); if (!name) continue;
			let code = null;
			if (l.barcode && p.codes.some(c => c.text === l.barcode)) { const r = await call('erpnext.stock.utils.scan_barcode', { search_value: l.barcode }).catch(() => null); if (r && r.item_code) code = r.item_code; }
			if (!code) { const f = await list('Item', { item_name: name, item_group: ['like', 'Home %'], disabled: 0 }, ['name']); code = f.length ? (f.find(x => (inBox || []).some(r => r.item === x.name)) || f[0]).name : null; } // two items can share a name: prefer the one already in this box
			const img = code ? (await call('frappe.client.get_value', { doctype: 'Item', filters: code, fieldname: 'image' })).image : null;
			lines.push(Object.assign({}, l, { name, code, has_img: !!img, crop: await cropBlob(p.bmp, l.bbox), keep: true, barcode: p.codes.some(c => c.text === l.barcode) ? l.barcode : '' }));
		}
		// Duplicate warnings: a line already counted in this box, an item already in another box,
		// or a NEW name that looks like an item already stocked anywhere starts unticked with a yellow note.
		const all = await loadStock();
		const here = b => b === box || (isGroup(box) && under(b, box));
		const inHere = all.filter(r => here(r.box));
		const byItem = {};
		all.forEach(r => { const it = byItem[r.item] = byItem[r.item] || { name: r.name, boxes: {} }; it.boxes[r.box] = (it.boxes[r.box] || 0) + (+r.qty || 0); });
		const where = it => Object.entries(it.boxes).filter(([, q]) => q > 0).slice(0, 2).map(([b, q]) => pathOf(b) + ' (' + q + ')').join(', ');
		for (const l of lines) {
			l.warn = [];
			const it = l.code && byItem[l.code];
			if (it) {
				const hq = Object.entries(it.boxes).filter(([b]) => here(b)).reduce((a, [, q]) => a + q, 0);
				if (hq > 0) l.warn.push('Already in this box: ' + hq + '. Tick only if these are extra.');
				else if (where(it)) l.warn.push('This item is already in ' + where(it) + '. If you moved it here, use Move on that box instead.');
			} else if (!l.code) {
				Object.entries(byItem).map(([c, x]) => ({ x, s: looksLike(l.name, x.name) })).filter(o => o.s > 0).sort((a, b) => b.s - a.s).slice(0, 2)
					.forEach(o => l.warn.push('Looks like "' + o.x.name + '", already in ' + where(o.x) + '. If it is the same thing, leave this line out.'));
			}
			if (l.warn.length) l.keep = false;
		}
		const boxInfo = { items: new Set(inHere.map(r => r.item)).size, units: inHere.reduce((a, r) => a + (+r.qty || 0), 0) };
		reviewDialog(box, lines, res, Math.round((Date.now() - t0) / 1000), boxInfo);
	}
	// same product, different wording: share most words (case and punctuation ignored)
	function looksLike(a, b) {
		const skip = new Set(['and', 'with', 'the', 'for', 'of', 'in', 'to', 'on', 'pack', 'set', 'kit', 'bag', 'box', 'assorted', 'old', 'new', 'model', 'unknown']);
		const tk = s => new Set(String(s || '').toLowerCase().replace(/[^a-z0-9]+/g, ' ').split(' ').filter(t => (t.length > 1 || /\d/.test(t)) && !skip.has(t))
			.map(t => t.length > 3 && /[^s]s$/.test(t) ? t.slice(0, -1) : t));
		const A = tk(a), B = tk(b); if (!A.size || !B.size) return 0;
		// sizes and model codes (1GB vs 2GB, MBD2300RC): both named and different -> different items
		const na = [...A].filter(t => /\d/.test(t)), nb = [...B].filter(t => /\d/.test(t));
		if (na.length && nb.length && !na.some(t => B.has(t))) return 0;
		let n = 0; A.forEach(t => { if (B.has(t)) n++; });
		const j = n / (A.size + B.size - n), c = n / Math.min(A.size, B.size);
		return (j >= 0.6 || (c >= 0.75 && n >= 3) || (c >= 0.6 && n >= 4)) ? Math.max(j, c * 0.9) : 0;
	}
	function reviewDialog(box, lines, res, secs, boxInfo) {
		boxInfo = boxInfo || { items: 0, units: 0 };
		const sure = c => c === 'high' ? 'yes' : c === 'medium' ? '<span class="fair">fairly</span>' : '<span class="uns">UNSURE</span>';
		// the dialog lives outside the block's shadow root, so it carries its own styles
		const html = `<style>.hinv-rv .ln{border-bottom:1px solid #ddd;padding:8px 0}.hinv-rv .top{display:flex;gap:8px;align-items:flex-start}
			.hinv-rv img{width:72px;height:72px;flex:0 0 72px;object-fit:contain;background:#f3f3f3;border-radius:4px}.hinv-rv .nm{flex:1;min-width:0}
			.hinv-rv .row{display:flex;flex-wrap:wrap;gap:6px;margin-top:6px;padding-left:24px}.hinv-rv .row>*{flex:1 1 90px;min-width:0}
			.hinv-rv input,.hinv-rv select{width:100%}.hinv-rv input[type=checkbox]{width:auto;margin-top:6px}.hinv-rv .uns{color:#c00;font-weight:600}.hinv-rv .fair{color:#b60}
			.hinv-rv .wrn,.hinv-ban{color:#7a4f00;background:#fff3cd;border:1px solid #f0d58a;border-radius:4px;padding:4px 8px;margin-top:4px}.hinv-ban{margin:0 0 8px;font-weight:600}</style>
			${boxInfo.items ? `<div class="hinv-ban">This box already holds ${boxInfo.items} items (${boxInfo.units} units). Add only what is not counted yet: lines with a yellow note start unticked; tick one only if it really is extra. If this photo shows things already entered, close this window without posting.</div>` : ''}
			<p class="text-muted">${esc(res.photo_note || '')} (${secs} s). Untick a line to leave it out; fix names and counts here. Nothing is posted yet.</p>
			<div class="hinv-rv">${lines.map((l, i) => `<div class="ln" data-i="${i}"><div class="top"><input type="checkbox" data-f="keep" ${l.keep ? 'checked' : ''}><img src="${l.crop.url}">
			<div class="nm"><input data-f="name" value="${esc(l.name)}"><div class="text-muted small"><span title="${esc(l.code || '')}">${l.code ? 'existing item' : 'NEW item'}</span> &middot; sure: ${sure(l.confidence)}${l.estimated ? ' &middot; count estimated' : ''}${l.barcode ? ' &middot; barcode ' + esc(l.barcode) : ''}<br>${esc(l.note || '')}</div>
			${(l.warn || []).length ? '<div class="wrn">' + l.warn.map(esc).join('<br>') + '</div>' : ''}</div></div>
			<div class="row"><input data-f="qty" type="number" min="0" step="any" value="${esc(l.qty)}" title="Count"><select data-f="uom">${UOMS.map(u => `<option ${u === l.uom ? 'selected' : ''}>${u}</option>`).join('')}</select>
			${l.code ? '' : `<select data-f="group">${Object.keys(GKEY).map(g => `<option value="${g}" ${g === l.group ? 'selected' : ''}>${g}</option>`).join('')}</select>`}
			<input data-f="expiry" type="date" value="${esc(l.expiry || '')}" title="Best before (groceries)"></div></div>`).join('')}</div>`;
		const d = new frappe.ui.Dialog({ title: 'Items in this photo: ' + pathOf(box), size: 'extra-large', fields: [{ fieldtype: 'HTML', fieldname: 'h', options: html }],
			primary_action_label: 'Review', primary_action: async () => {
				d.$wrapper.find('.ln[data-i]').each((_, tr) => { const l = lines[+tr.dataset.i]; $(tr).find('[data-f]').each((_, el) => { const f = el.dataset.f; l[f] = f === 'keep' ? el.checked : f === 'qty' ? parseFloat(el.value) : el.value.trim(); }); });
				const keep = lines.filter(l => l.keep);
				if (!keep.length) return frappe.msgprint('Nothing ticked.');
				for (const l of keep) {
					if (!(l.qty > 0)) return frappe.msgprint('Count for ' + esc(l.name) + ' must be more than 0.');
					// names may have been edited: match again (a barcode match stays)
					const f = await list('Item', { item_name: l.name.slice(0, 140), item_group: ['like', 'Home %'], disabled: 0 }, ['name']);
					l.code = f.length ? f[0].name : (l.barcode ? l.code : null);
					l.grocery = l.code ? !!(await call('frappe.client.get_value', { doctype: 'Item', filters: l.code, fieldname: 'has_batch_no' })).has_batch_no : l.group === 'groceries';
					if (l.grocery && !l.expiry) return frappe.msgprint('Groceries need a best-before date: ' + esc(l.name) + '. Read it from the pack, or untick the line.');
				}
				d.hide();
				const tgt = isGroup(box) ? base(box) + ' Open' + SUF : box;
				const sum = keep.map(l => `<b>${esc(l.qty)}</b> ${esc(l.uom || 'Nos')} x ${esc(l.name)}${l.code ? '' : ' (new)'}${l.expiry ? ' exp ' + esc(l.expiry) : ''}${(l.warn || []).length ? ' <span style="color:#b60;font-weight:600">(check: ' + esc(l.warn[0]) + ')</span>' : ''}`).join('<br>');
				const nw = keep.filter(l => (l.warn || []).length).length;
				confirmPost('Put into ' + pathOf(box), `${sum}<br><br>${keep.length} lines, ${keep.filter(l => !l.code).length} new items (each gets its picture cut from this photo).${nw ? `<br><b style="color:#b60">${nw} ticked line(s) may already be counted: Confirm adds them again.</b>` : ''}`, async () => {
					const rows = [];
					for (const l of keep) {
						if (!l.code) {
							const code = 'HOME-' + l.name.toUpperCase().replace(/[^A-Z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 50);
							const doc = { doctype: 'Item', item_code: code, item_name: l.name.slice(0, 140), item_group: GKEY[l.group] || 'Home Household', stock_uom: UOMS.includes(l.uom) ? l.uom : 'Nos', is_stock_item: 1, include_item_in_manufacturing: 0, valuation_rate: 0, description: (l.note || l.name) + (l.estimated ? ' Count is an estimate from the photo.' : '') };
							if (l.barcode) doc.barcodes = [{ barcode: l.barcode }];
							if (l.grocery) Object.assign(doc, { has_batch_no: 1, has_expiry_date: 1, create_new_batch: 0 });
							l.code = (await call('frappe.client.insert', { doc })).name; l.has_img = false;
						}
						if (!l.has_img) { try { await uploadItemPicture(l.code, l.crop.blob); } catch (e) { frappe.show_alert({ message: 'No picture added for ' + l.name, indicator: 'orange' }); } }
						const row = { item_code: l.code, qty: l.qty, t_warehouse: tgt, basic_rate: 0, valuation_rate: 0, allow_zero_valuation_rate: 1 };
						if (l.grocery) { row.batch_no = await ensureBatch(l.code, l.expiry); row.use_serial_batch_fields = 1; }
						rows.push(row);
					}
					if (isGroup(box) && !S.all[tgt]) await call('frappe.client.insert', { doc: { doctype: 'Warehouse', warehouse_name: base(box) + ' Open', company: CO, parent_warehouse: box, is_group: 0 } });
					const ins = await call('frappe.client.insert', { doc: { doctype: 'Stock Entry', company: CO, stock_entry_type: 'Material Receipt', items: rows } });
					await call('frappe.client.submit', { doc: ins });
					S.box = box;
				});
			} });
		d.show();
	}

	// ---- Add item (scan result or typed) ----
	async function addDialog(pre) {
		pre = pre || {};
		if (!S.box) return frappe.msgprint('Choose a box first.');
		const d = new frappe.ui.Dialog({ title: 'Add to ' + pathOf(S.box), fields: [
			{ fieldname: 'item_name', label: 'Item (exact name of an existing item, or a new name)', fieldtype: 'Data', reqd: 1, default: pre.item_name },
			{ fieldname: 'group', label: 'Group (new items)', fieldtype: 'Select', options: GROUPS.join('\n'), default: pre.group || 'Home Household' },
			{ fieldname: 'barcode', label: 'Barcode (optional)', fieldtype: 'Data', default: pre.barcode },
			{ fieldname: 'qty', label: 'How many', fieldtype: 'Float', reqd: 1, default: 1 },
			{ fieldname: 'expiry', label: 'Best before (groceries)', fieldtype: 'Date', default: pre.expiry },
				{ fieldname: 'image', label: 'Picture (new items: a product image, else a photo of the item)', fieldtype: 'Attach Image' }],
			primary_action_label: 'Review', primary_action: async v => {
				let item = pre.item_code;
				if (!item) { const f = await list('Item', { item_name: v.item_name.trim(), item_group: ['like', 'Home %'], disabled: 0 }, ['name', 'item_group', 'has_batch_no']); item = f.length ? f[0].name : null; }
				const isNew = !item, grocery = isNew ? v.group === 'Home Groceries' : !!(await call('frappe.client.get_value', { doctype: 'Item', filters: item, fieldname: 'has_batch_no' })).has_batch_no;
				if (grocery && !v.expiry) return frappe.msgprint('Groceries need a best-before date. If it is not visible, ask or leave it out.');
				d.hide();
				const tgt = isGroup(S.box) ? base(S.box) + ' Open' + SUF : S.box;
				confirmPost('Add to ' + pathOf(S.box), `Put <b>${esc(v.qty)}</b> x ${esc(v.item_name)}${isNew ? ' (new item, ' + esc(v.group) + ')' : ''}${grocery ? ' expiring ' + esc(v.expiry) : ''} into ${esc(pathOf(S.box))}.`, async () => {
					if (isNew) {
						const code = 'HOME-' + v.item_name.toUpperCase().replace(/[^A-Z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 50);
						const doc = { doctype: 'Item', item_code: code, item_name: v.item_name.trim().slice(0, 140), item_group: v.group, stock_uom: 'Nos', is_stock_item: 1, include_item_in_manufacturing: 0, valuation_rate: 0, description: v.item_name };
						if (v.barcode) doc.barcodes = [{ barcode: v.barcode }];
							if (v.image) doc.image = v.image;
						if (grocery) Object.assign(doc, { has_batch_no: 1, has_expiry_date: 1, create_new_batch: 0 });
						item = (await call('frappe.client.insert', { doc })).name;
							if (!v.image && pre.image_url) { try { await attachFromUrl(item, pre.image_url); } catch (e) { frappe.show_alert({ message: 'No picture added for ' + v.item_name + ': upload one on the item.', indicator: 'orange' }); } }
					}
					const batch = grocery ? await ensureBatch(item, v.expiry) : null;
					if (isGroup(S.box) && !S.all[tgt]) await call('frappe.client.insert', { doc: { doctype: 'Warehouse', warehouse_name: base(S.box) + ' Open', company: CO, parent_warehouse: S.box, is_group: 0 } });
					await postStock('in', tgt, item, v.qty, batch);
				}); } }); d.show();
	}

	// ---- Scan / type ----
	async function onScan(text) {
		text = String(text || '').trim(); if (!text) return;
		$b.find('#hi-scan').val('');
		if (S.all[text] && !TOP.includes(text)) { S.box = text; return setTab('box'); }
		const asBox = Object.keys(S.all).find(k => !TOP.includes(k) && (k.toLowerCase() === text.toLowerCase() || k.toLowerCase() === (text + SUF).toLowerCase()));
		if (asBox) { S.box = asBox; return setTab('box'); }
		if (/^\d{6,14}$/.test(text)) {
			// a camera reads a UPC-A as a 13-digit EAN with a leading 0: try both spellings
			const cands = [text]; if (/^0\d{12}$/.test(text)) cands.push(text.slice(1)); if (/^\d{12}$/.test(text)) cands.push('0' + text);
			let r = null; for (const c of cands) { r = await call('erpnext.stock.utils.scan_barcode', { search_value: c }).catch(() => null); if (r && r.item_code) break; }
			if (r && r.item_code) { const nm = await call('frappe.client.get_value', { doctype: 'Item', filters: r.item_code, fieldname: 'item_name' }); setTab('box'); return addDialog({ item_code: r.item_code, item_name: nm.item_name, barcode: text }); }
			return unknownBarcode(text);
		}
		setTab('find'); rFind(text);
	}
	// a scanned number no item has: attach it to an existing item (the usual case for tools and parts) or add a new item
	function unknownBarcode(text) {
		const d = new frappe.ui.Dialog({ title: 'New barcode ' + text, fields: [
			{ fieldtype: 'HTML', fieldname: 'm', options: '<p>No item has this barcode yet.</p>' },
			{ fieldname: 'item', label: 'Attach it to this existing item', fieldtype: 'Link', options: 'Item', get_query: () => ({ filters: { item_group: ['like', 'Home %'], disabled: 0 } }) }],
			primary_action_label: 'Attach to item', primary_action: async v => {
				if (!v.item) return frappe.msgprint('Pick the item first, or press Add as new item.');
				const doc = await call('frappe.client.get', { doctype: 'Item', name: v.item });
				if (!/^HOME-/.test(doc.name)) return frappe.msgprint('Home items only.');
				doc.barcodes = (doc.barcodes || []).concat([{ barcode: text }]);
				await call('frappe.client.save', { doc });
				d.hide(); S.stock = null; frappe.show_alert({ message: 'Barcode ' + text + ' saved on ' + doc.item_name, indicator: 'green' }); render();
			},
			secondary_action_label: 'Add as new item', secondary_action: () => { d.hide(); newFromBarcode(text); } }); d.show();
	}
	async function newFromBarcode(text) {
		{
			let p = {}; try { const j = await (await fetch(`https://world.openfoodfacts.org/api/v2/product/${text}.json?fields=product_name,brands,quantity,image_front_url`)).json();
				if (j.status === 1) { const x = j.product, br = (x.brands || '').split(',')[0].trim(); p = { item_name: [br && !(x.product_name || '').toLowerCase().includes(br.split(' ')[0].toLowerCase()) ? br : '', x.product_name, (x.quantity || '').replace(/\s*[e℮]$/, '')].filter(Boolean).join(' '), group: 'Home Groceries', image_url: x.image_front_url }; } } catch (e) { /* offline: type it */ }
			setTab('box'); return addDialog(Object.assign({ barcode: text }, p));
		}
	}
	$b.find('#hi-scan').on('keydown', e => { if (e.key === 'Enter') onScan(e.target.value); });
	$b.find('#hi-cam').on('click', () => new frappe.ui.Scanner({ dialog: true, multiple: false, on_scan: d => onScan(d && d.decodedText || d && d.result && d.result.text) }));
	$b.find('.tabs button').on('click', e => setTab(e.currentTarget.dataset.t));
	// tap a thumbnail to see it large
	$b.on('click', 'img.th, .photos img', e => { e.preventDefault(); const src = e.currentTarget.getAttribute('src'); const d = new frappe.ui.Dialog({ title: $(e.currentTarget).closest('tr').find('td:first').text().trim() || 'Photo', fields: [{ fieldtype: 'HTML', fieldname: 'big', options: `<img src="${esc(src)}" style="width:100%;max-height:75vh;object-fit:contain">` }] }); d.show(); });
	loadBoxes().then(() => { const ro = frappe.route_options; if (ro && ro.find) { frappe.route_options = null; S.q = ro.find; setTab('find'); } else setTab('box'); });
})();
