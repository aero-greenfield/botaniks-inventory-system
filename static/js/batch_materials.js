// ADDED: planned-deduction-mode feature.
// Shared renderer for the "Materials" drawer on the batches and manage-batches pages, which both
// read GET /batches/<id>/materials. That endpoint returns {materials, planned, fifo}:
//   planned = true  -> these are lots RESERVED by a deferred Planned batch, not yet deducted.
//   fifo    = true  -> deferred Planned batch with no picks; oldest lots get used at promotion.
// A deferred batch has zero batch_materials rows until it promotes, so without the planned/fifo
// distinction the drawer would say "No materials recorded" for a batch whose lots were chosen.

function renderBatchMaterials(data) {
    var materials = (data && data.materials) || [];

    if (!materials.length) {
        if (data && data.fifo) {
            return '<em>No lots selected — the oldest lots (FIFO) will be used on the planned completion date.</em>';
        }
        return '<em>No materials recorded for this batch.</em>';
    }

    var html = '';
    if (data.planned) {
        html += '<div class="materials-caption">Reserved — not yet deducted. These lots come off stock on the planned completion date.</div>';
    }
    html += '<table class="materials-inner-table"><thead><tr>' +
            '<th>Material</th><th>Lot #</th>' +
            // cost-of-material feature — Cost/Unit column in the materials expansion panel.
            '<th class="center">' + (data.planned ? 'Quantity Reserved' : 'Quantity Used') + '</th><th class="center">Unit</th><th class="center">Cost/Unit</th>' +
            '</tr></thead><tbody>';

    return html + renderRows(materials, 0) + '</tbody></table>';
}

// CHANGED: nested-mix-materials feature — a row whose lot came out of a mix batch carries
// m.components (that mix batch's own materials, same shape). They render as indented ↳ rows
// directly beneath it, recursing for mix-inside-mix. Quantities on those rows are what the WHOLE
// mix batch used, not this batch's share of it, hence the caption on the mix row.
function renderRows(materials, depth) {
    var html = '';
    materials.forEach(function (m) {
        var cpu = (m.cost_per_unit != null && m.cost_per_unit > 0) ? '$' + parseFloat(m.cost_per_unit).toFixed(2) : '—';
        // A reserved lot can expire or be used up before the planned date. Flag it here rather than
        // letting the batch silently fail to promote.
        var stale = (m.lot_status && m.lot_status !== 'active')
            ? ' <span class="badge badge-out">unavailable</span>' : '';
        var subs = m.components || [];
        var name = depth
            ? '<span style="display:inline-block;margin-left:calc(var(--sp-4) * ' + depth + ');color:var(--text-muted)">↳ ' + m.material_name + '</span>'
            : m.material_name;
        // organic-traceability: each lot's status frozen at creation, so the chain reads true end to end.
        if (m.is_organic) name += '<span class="attr-tag">Organic</span>';
        if (subs.length) {
            name += '<div style="font-size:12px;color:var(--text-muted);margin-left:calc(var(--sp-4) * ' + depth + ')">ingredients of the whole mix batch below</div>';
        }
        html += '<tr><td>' + name + '</td><td>' + m.lot_number + stale + '</td><td class="num center">' +
                m.quantity_used + '</td><td class="center">' + m.unit + '</td><td class="num center">' + cpu + '</td></tr>';
        html += renderRows(subs, depth + 1);
    });
    return html;
}
