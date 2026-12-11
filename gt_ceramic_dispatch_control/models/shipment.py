# Copyright 2026 Golok Technology. License OPL-1.
import json
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from .dispatch_authorization import CompletionSink, _DONE


class Frozen(models.AbstractModel):
    _name = 'gt.ceramic.frozen'
    _description = 'Immutable Completed Shipment Record'

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Completed shipment evidence is created only by successful stock completion.'))

    def write(self, vals):
        raise AccessError(_('Completed shipment evidence is immutable.'))

    def unlink(self):
        raise AccessError(_('Completed shipment evidence must be preserved.'))


class Shipment(models.Model):
    _name = 'gt.ceramic.shipment'
    _inherit = 'gt.ceramic.frozen'
    _description = 'Completed Ceramic Shipment Snapshot'
    _order = 'completed_at desc, id desc'
    name = fields.Char(required=True)
    company_id = fields.Many2one('res.company', required=True, index=True, ondelete='restrict')
    picking_id = fields.Many2one('stock.picking', required=True, index=True, ondelete='restrict')
    dispatch_id = fields.Many2one('gt.ceramic.dispatch', required=True, index=True, ondelete='restrict')
    warehouse_id = fields.Many2one('stock.warehouse', index=True, ondelete='restrict')
    partner_id = fields.Many2one('res.partner', required=True, index=True, ondelete='restrict')
    shipping_id = fields.Many2one('res.partner', required=True, ondelete='restrict')
    sale_ids = fields.Many2many('sale.order')
    completed_at = fields.Datetime(required=True, index=True)
    customer_name = fields.Char(required=True)
    shipping_name = fields.Char(required=True)
    shipping_address = fields.Text()
    order_references = fields.Char()
    warehouse_name = fields.Char()
    operator_id = fields.Many2one('res.users', ondelete='restrict')
    inspector_id = fields.Many2one('res.users', ondelete='restrict')
    full_boxes = fields.Integer()
    loose_pieces = fields.Integer()
    total_pieces = fields.Integer()
    area_sqm = fields.Float(digits=(16, 4))
    area_sqft = fields.Float(digits=(16, 4))
    actual_pallets = fields.Integer(string='Actual Pallet Movements')
    unpalletized_boxes = fields.Integer()
    with_concession = fields.Boolean(index=True)
    concession_ids = fields.Many2many('gt.ceramic.concession')
    line_ids = fields.One2many('gt.ceramic.shipment.line', 'shipment_id')
    pallet_ids = fields.One2many('gt.ceramic.shipment.pallet', 'shipment_id')
    content_ids = fields.One2many('gt.ceramic.shipment.content', 'shipment_id')
    internal_payload = fields.Json(groups='gt_ceramic_dispatch_control.group_dispatch_manager,gt_ceramic_dispatch_control.group_auditor')
    returned_area_sqm = fields.Float(compute='_compute_returns', compute_sudo=False, digits=(16, 4))
    net_area_sqm = fields.Float(compute='_compute_returns', compute_sudo=False, digits=(16, 4))
    return_allocation_warning = fields.Boolean(compute='_compute_returns', compute_sudo=False)
    _picking_unique = models.Constraint('UNIQUE(picking_id)', 'One completed ceramic shipment snapshot is permitted per Delivery Order.')

    def _authorize(self):
        self.check_access('read')
        for shipment in self:
            if shipment.company_id not in self.env.companies or shipment.picking_id.state != 'done':
                raise AccessError(_('Only an authorized completed shipment is available.'))
            shipment.picking_id.check_access('read')

    @api.model
    def _capture(self, picking, doc):
        picking.check_access('write')
        doc._authorize()
        baselines = doc.line_ids.requirement_id._baselines()
        approved = doc.concession_ids.filtered(lambda c: c._valid_approval())
        lines, contents = [], []
        for line in doc.line_ids.sorted('id'):
            req = line.requirement_id
            packaging = json.loads(line.packaging_snapshot)
            baseline = baselines[req.id]
            meta = self.env['gt.ceramic.lot.profile'].with_context(active_test=False).search([
                ('company_id', '=', picking.company_id.id), ('lot_id', '=', line.lot_id.id)], limit=1)
            own_approvals = approved.filtered(lambda c: c.exception_id.line_id == line)
            lines.append({'plan_line_id': line.id, 'move_id': line.move_id.id, 'requirement_id': req.id,
                'sale_line_id': req.sale_line_id.id, 'product_id': line.product_id.id, 'lot_id': line.lot_id.id,
                'product_name': line.product_id.display_name, 'product_reference': line.product_id.default_code or '',
                'lot_name': line.lot_id.name, 'batch': line.batch, 'shade': line.shade, 'calibre': line.calibre,
                'shade_id': meta.shade_id.id, 'calibre_id': meta.calibre_id.id,
                'expected_shade': req.ceramic_shade_id.code or '', 'expected_calibre': req.ceramic_calibre_id.code or '',
                'baseline_shade_id': req.ceramic_shade_id.id or (baseline.get('shade_ids') or [meta.shade_id.id])[0],
                'baseline_calibre_id': req.ceramic_calibre_id.id or (baseline.get('calibre_ids') or [meta.calibre_id.id])[0],
                'baseline_lot_id': req.ceramic_lot_id.id or (baseline.get('lot_ids') or [line.lot_id.id])[0],
                'tile_size': '%s x %s mm' % (packaging['length_mm'], packaging['width_mm']),
                'quantity': line.quantity, 'uom_name': line.product_id.uom_id.name,
                'stock_mode': packaging['stock_mode'], 'pieces_per_box': packaging['pieces_per_box'],
                'full_boxes': line.boxes, 'loose_pieces': line.loose,
                'total_pieces': req.packaging(line.quantity)['total_pieces'],
                'area_sqm': line.area_sqm, 'area_sqft': line.area_sqft,
                'coverage_per_box': packaging['effective_coverage_sqm'], 'packaging_snapshot': line.packaging_snapshot,
                'with_concession': bool(own_approvals)})
        for observation in doc.observation_ids.sorted('id'):
            contents.append({'plan_line_id': observation.line_id.id, 'pallet_identifier': observation.pallet_id.identifier or False,
                'product_name': observation.product_id.display_name, 'lot_name': observation.lot_id.name,
                'shade': observation.shade, 'calibre': observation.calibre, 'batch': observation.batch,
                'full_boxes': observation.boxes, 'loose_pieces': observation.loose,
                'total_pieces': observation.total_pieces, 'area_sqm': observation.area_sqm, 'area_sqft': observation.area_sqft})
        return {'lines': lines, 'contents': contents, 'pallets': [
            {'identifier': p.identifier, 'package_name': p.package_id.name or '', 'package_id': p.package_id.id or False}
            for p in doc.pallet_ids.sorted('id')], 'concession_ids': approved.ids,
            'internal_payload': doc._snapshot_data()}

    @api.model
    def _complete(self, picking, doc, capture):
        if picking.state != 'done' or doc.state != 'verified':
            raise ValidationError(_('Completed shipment evidence requires successful actual stock completion.'))
        existing = self.search([('picking_id', '=', picking.id)])
        if existing:
            raise ValidationError(_('A completed shipment snapshot already exists.'))
        actual = defaultdict(float)
        for ml in picking.move_line_ids.filtered(lambda l: l.state == 'done' and l.move_id.ceramic_requirement_id):
            actual[(ml.move_id.id, ml.lot_id.id)] += ml.uom_id._compute_quantity(ml.quantity, ml.product_id.uom_id, round=False)
        expected = {(line['move_id'], line['lot_id']): line['quantity'] for line in capture['lines']}
        if dict(actual) != expected:
            raise ValidationError(_('Actual completed stock quantities differ from the protected physical authorization.'))
        lines = capture['lines']
        values = {'name': picking.name, 'company_id': picking.company_id.id, 'picking_id': picking.id,
            'dispatch_id': doc.id, 'warehouse_id': doc.warehouse_id.id or False, 'partner_id': doc.partner_id.id,
            'shipping_id': doc.shipping_id.id, 'sale_ids': [(6, 0, doc.sale_ids.ids)],
            'completed_at': max(picking.move_ids.filtered('ceramic_requirement_id').mapped('date')),
            'customer_name': doc.partner_id.display_name, 'shipping_name': doc.shipping_id.display_name,
            'shipping_address': doc.shipping_id.contact_address, 'order_references': ', '.join(doc.sale_ids.mapped('name')),
            'warehouse_name': doc.warehouse_id.display_name or _('Unresolved warehouse'),
            'operator_id': doc.operator_id.id, 'inspector_id': doc.verified_by.id,
            'full_boxes': sum(l['full_boxes'] for l in lines), 'loose_pieces': sum(l['loose_pieces'] for l in lines),
            'total_pieces': sum(l['total_pieces'] for l in lines), 'area_sqm': sum(l['area_sqm'] for l in lines),
            'area_sqft': sum(l['area_sqft'] for l in lines), 'actual_pallets': len(capture['pallets']),
            'unpalletized_boxes': sum(c['full_boxes'] for c in capture['contents'] if not c['pallet_identifier']),
            'with_concession': bool(capture['concession_ids']), 'concession_ids': [(6, 0, capture['concession_ids'])],
            'internal_payload': capture['internal_payload']}
        # Technical creation only. Source access and actual completion were
        # checked above; no elevated retrieval is used by any report.
        shipment = super(Frozen, self.sudo().with_context({})).create(values)
        by_plan, by_identifier = {}, {}
        for line in lines:
            line = dict(line)
            plan_id = line.pop('plan_line_id')
            line.update(shipment_id=shipment.id)
            frozen = super(Frozen, self.env['gt.ceramic.shipment.line'].sudo().with_context({})).create(line)
            by_plan[plan_id] = frozen.id
        for pallet in capture['pallets']:
            pallet = dict(pallet, shipment_id=shipment.id)
            frozen = super(Frozen, self.env['gt.ceramic.shipment.pallet'].sudo().with_context({})).create(pallet)
            by_identifier[pallet['identifier']] = frozen.id
        for content in capture['contents']:
            content = dict(content)
            content['line_id'] = by_plan[content.pop('plan_line_id')]
            content['pallet_id'] = by_identifier.get(content.pop('pallet_identifier'), False)
            content['shipment_id'] = shipment.id
            super(Frozen, self.env['gt.ceramic.shipment.content'].sudo().with_context({})).create(content)
        return shipment.with_env(self.env)

    def _compute_returns(self):
        lines = self.line_ids
        information = lines._return_totals()
        for shipment in self:
            selected = [information[line.id] for line in shipment.line_ids]
            shipment.returned_area_sqm = sum(v['area_sqm'] for v in selected)
            shipment.net_area_sqm = shipment.area_sqm - shipment.returned_area_sqm
            shipment.return_allocation_warning = any(v['unallocated'] for v in selected)

    def action_packing_list(self):
        self._authorize()
        return self.env.ref('gt_ceramic_dispatch_control.action_ceramic_packing_list').report_action(self)


class ShipmentLine(models.Model):
    _name = 'gt.ceramic.shipment.line'
    _inherit = 'gt.ceramic.frozen'
    _description = 'Completed Ceramic Product and Lot Snapshot'
    _rec_name = 'product_name'
    shipment_id = fields.Many2one('gt.ceramic.shipment', required=True, index=True, ondelete='restrict')
    company_id = fields.Many2one(related='shipment_id.company_id', store=True, index=True)
    picking_id = fields.Many2one(related='shipment_id.picking_id', store=True, index=True)
    partner_id = fields.Many2one(related='shipment_id.partner_id', store=True, index=True)
    shipping_id = fields.Many2one(related='shipment_id.shipping_id', store=True, index=True)
    warehouse_id = fields.Many2one(related='shipment_id.warehouse_id', store=True, index=True)
    completed_at = fields.Datetime(related='shipment_id.completed_at', store=True, index=True)
    move_id = fields.Many2one('stock.move', required=True, index=True, ondelete='restrict')
    requirement_id = fields.Many2one('gt.ceramic.requirement', required=True, index=True, ondelete='restrict')
    sale_line_id = fields.Many2one('sale.order.line', required=True, index=True, ondelete='restrict')
    product_id = fields.Many2one('product.product', required=True, index=True, ondelete='restrict')
    lot_id = fields.Many2one('stock.lot', required=True, index=True, ondelete='restrict')
    shade_id = fields.Many2one('gt.ceramic.shade', string='Shade Master', required=True, ondelete='restrict')
    calibre_id = fields.Many2one('gt.ceramic.calibre', string='Calibre Master', required=True, ondelete='restrict')
    baseline_shade_id = fields.Many2one('gt.ceramic.shade', ondelete='restrict')
    baseline_calibre_id = fields.Many2one('gt.ceramic.calibre', ondelete='restrict')
    baseline_lot_id = fields.Many2one('stock.lot', ondelete='restrict')
    product_name = fields.Char(required=True)
    product_reference = fields.Char()
    lot_name = fields.Char(required=True)
    batch = fields.Char()
    shade = fields.Char(index=True)
    calibre = fields.Char(index=True)
    expected_shade = fields.Char()
    expected_calibre = fields.Char()
    tile_size = fields.Char()
    quantity = fields.Float(string='Completed Stock Units')
    uom_name = fields.Char()
    stock_mode = fields.Selection([('piece', 'Physical pieces'), ('box', 'Full boxes')], readonly=True)
    pieces_per_box = fields.Integer(readonly=True)
    full_boxes = fields.Integer()
    loose_pieces = fields.Integer()
    total_pieces = fields.Integer()
    area_sqm = fields.Float(digits=(16, 4))
    area_sqft = fields.Float(digits=(16, 4))
    coverage_per_box = fields.Float(digits=(16, 6))
    packaging_snapshot = fields.Text(groups='gt_ceramic_dispatch_control.group_dispatch_manager,gt_ceramic_dispatch_control.group_auditor')
    with_concession = fields.Boolean(index=True)
    returned_quantity = fields.Float(compute='_compute_return_fields', compute_sudo=False)
    returned_area_sqm = fields.Float(compute='_compute_return_fields', compute_sudo=False, digits=(16, 4))
    net_quantity = fields.Float(compute='_compute_return_fields', compute_sudo=False)
    net_area_sqm = fields.Float(compute='_compute_return_fields', compute_sudo=False, digits=(16, 4))
    unallocated_returns = fields.Boolean(compute='_compute_return_fields', compute_sudo=False)

    def _return_totals(self):
        result = {line.id: {'units': 0, 'area_sqm': 0, 'unallocated': False} for line in self}
        if not self:
            return result
        descendants = self.env['stock.move']
        frontier = self.move_id
        while frontier:
            following = self.env['stock.move'].search([('origin_returned_move_id', 'in', frontier.ids),
                ('company_id', 'in', self.company_id.ids), ('id', 'not in', descendants.ids)])
            descendants |= following
            frontier = following
        returns = self.env['gt.ceramic.return.analysis'].search([('move_id', 'in', descendants.ids)])
        unlinked = self.env['gt.ceramic.return.analysis'].search([('company_id', 'in', self.company_id.ids),
            ('product_id', 'in', self.product_id.ids), ('move_id.origin_returned_move_id', '=', False)])
        returns |= unlinked
        by_key = {(line.move_id.id, line.lot_id.id): line for line in self}
        for row in returns:
            root = row._original_move()
            matching = by_key.get((root.id, row.lot_id.id))
            if matching:
                result[matching.id]['units'] += row.signed_quantity
            elif root.id in self.move_id.ids:
                for line in self.filtered(lambda l: l.move_id == root):
                    result[line.id]['unallocated'] = True
            elif not root:
                for line in self.filtered(lambda l: l.company_id == row.company_id and l.product_id == row.product_id
                        and (not row.partner_id or row.partner_id.commercial_partner_id == l.partner_id)):
                    result[line.id]['unallocated'] = True
        for line in self:
            qty = result[line.id]['units']
            # Historical scalar ratio, never current product configuration.
            result[line.id]['area_sqm'] = qty * line.area_sqm / line.quantity if line.quantity else 0
            result[line.id]['unallocated'] |= qty < 0 or qty > line.quantity
        return result

    def _compute_return_fields(self):
        values = self._return_totals()
        for line in self:
            data = values[line.id]
            line.returned_quantity, line.returned_area_sqm = data['units'], data['area_sqm']
            line.net_quantity, line.net_area_sqm = line.quantity - data['units'], line.area_sqm - data['area_sqm']
            line.unallocated_returns = data['unallocated']


class PalletSnapshot(models.Model):
    _name = 'gt.ceramic.shipment.pallet'
    _inherit = 'gt.ceramic.frozen'
    _description = 'Completed Physical Pallet Movement'
    _rec_name = 'identifier'
    shipment_id = fields.Many2one('gt.ceramic.shipment', required=True, index=True, ondelete='restrict')
    company_id = fields.Many2one(related='shipment_id.company_id', store=True, index=True)
    picking_id = fields.Many2one(related='shipment_id.picking_id', store=True, index=True)
    partner_id = fields.Many2one(related='shipment_id.partner_id', store=True, index=True)
    warehouse_id = fields.Many2one(related='shipment_id.warehouse_id', store=True, index=True)
    completed_at = fields.Datetime(related='shipment_id.completed_at', store=True, index=True)
    identifier = fields.Char(required=True)
    package_id = fields.Many2one('stock.package', ondelete='restrict')
    package_name = fields.Char()
    content_ids = fields.One2many('gt.ceramic.shipment.content', 'pallet_id')
    movement_count = fields.Integer(default=1, readonly=True)


class ContentSnapshot(models.Model):
    _name = 'gt.ceramic.shipment.content'
    _inherit = 'gt.ceramic.frozen'
    _description = 'Completed Pallet or Unpalletized Content'
    shipment_id = fields.Many2one('gt.ceramic.shipment', required=True, index=True, ondelete='restrict')
    company_id = fields.Many2one(related='shipment_id.company_id', store=True, index=True)
    line_id = fields.Many2one('gt.ceramic.shipment.line', required=True, ondelete='restrict')
    pallet_id = fields.Many2one('gt.ceramic.shipment.pallet', index=True, ondelete='restrict')
    product_name = fields.Char(required=True)
    lot_name = fields.Char(required=True)
    shade = fields.Char()
    calibre = fields.Char()
    batch = fields.Char()
    full_boxes = fields.Integer()
    loose_pieces = fields.Integer()
    total_pieces = fields.Integer()
    area_sqm = fields.Float(digits=(16, 4))
    area_sqft = fields.Float(digits=(16, 4))


class ReturnAnalysis(models.Model):
    _name = 'gt.ceramic.return.analysis'
    _inherit = 'gt.ceramic.frozen'
    _description = 'Actual Completed Ceramic Customer Return'
    _auto = False
    _order = 'completed_at desc, id desc'
    stock_line_id = fields.Many2one('stock.move.line', readonly=True)
    move_id = fields.Many2one('stock.move', readonly=True)
    picking_id = fields.Many2one('stock.picking', readonly=True)
    company_id = fields.Many2one('res.company', readonly=True)
    partner_id = fields.Many2one('res.partner', readonly=True)
    product_id = fields.Many2one('product.product', readonly=True)
    lot_id = fields.Many2one('stock.lot', readonly=True)
    completed_at = fields.Datetime(readonly=True)
    quantity = fields.Float(readonly=True, string='Physical Stock Units')
    signed_quantity = fields.Float(readonly=True, string='Net Returned Stock Units')
    original_move_id = fields.Many2one('stock.move', compute='_compute_allocation', compute_sudo=False)
    shipment_line_id = fields.Many2one('gt.ceramic.shipment.line', compute='_compute_allocation', compute_sudo=False)
    allocation_state = fields.Selection([('linked', 'Reliably linked'), ('unallocated', 'Unallocated - review required')], compute='_compute_allocation')
    returned_area_sqm = fields.Float(compute='_compute_allocation', compute_sudo=False, digits=(16, 4))
    returned_physical_pieces = fields.Float(compute='_compute_allocation', compute_sudo=False)
    unit_basis = fields.Char(compute='_compute_allocation', compute_sudo=False)

    def init(self):
        self.env.cr.execute('''CREATE OR REPLACE VIEW gt_ceramic_return_analysis AS
            SELECT ml.id AS id, ml.id AS stock_line_id, ml.move_id, ml.picking_id, ml.company_id,
                   p.partner_id, ml.product_id, ml.lot_id, ml.date AS completed_at,
                   ml.quantity_product_uom AS quantity,
                   CASE WHEN src.usage = 'customer' THEN ml.quantity_product_uom ELSE -ml.quantity_product_uom END AS signed_quantity
            FROM stock_move_line ml JOIN stock_move m ON m.id=ml.move_id
            LEFT JOIN stock_picking p ON p.id=ml.picking_id
            JOIN stock_location src ON src.id=ml.location_id JOIN stock_location dst ON dst.id=ml.location_dest_id
            WHERE ml.state='done' AND m.state='done' AND (m.origin_returned_move_id IS NOT NULL OR src.usage='customer')
              AND ml.quantity_product_uom>0 AND ((src.usage='customer' AND dst.usage!='customer')
                OR (src.usage!='customer' AND dst.usage='customer'))
              AND EXISTS (SELECT 1 FROM gt_ceramic_profile pr WHERE pr.company_id=ml.company_id AND pr.product_id=ml.product_id)
        ''')

    def _original_move(self):
        self.ensure_one()
        move, seen = self.move_id, set()
        while move.origin_returned_move_id:
            if move.id in seen:
                return self.env['stock.move']
            seen.add(move.id)
            move = move.origin_returned_move_id
            move.check_access('read')
            if move.company_id != self.company_id or move.product_id != self.product_id or move.state != 'done':
                return self.env['stock.move']
        if move.location_dest_id.usage != 'customer' or move.location_id.usage == 'customer':
            return self.env['stock.move']
        return move

    def _compute_allocation(self):
        for row in self:
            original = row._original_move()
            line = self.env['gt.ceramic.shipment.line'].search([('move_id', '=', original.id), ('lot_id', '=', row.lot_id.id)], limit=1)
            row.original_move_id, row.shipment_line_id = original, line
            row.allocation_state = 'linked' if line else 'unallocated'
            row.returned_area_sqm = row.signed_quantity * line.area_sqm / line.quantity if line and line.quantity else 0
            row.returned_physical_pieces = row.signed_quantity * (line.pieces_per_box if line.stock_mode == 'box' else 1) if line else 0
            row.unit_basis = dict(line._fields['stock_mode'].selection).get(line.stock_mode, _('Unverified stock unit mapping')) if line else _('Unverified stock unit mapping')


class ShipmentPicking(models.Model):
    _inherit = 'stock.picking'
    ceramic_shipment_ids = fields.One2many('gt.ceramic.shipment', 'picking_id', readonly=True, copy=False,
        groups='gt_ceramic_dispatch_control.group_sales_user,gt_ceramic_dispatch_control.group_warehouse_operator,gt_ceramic_dispatch_control.group_dispatch_inspector,gt_ceramic_dispatch_control.group_dispatch_manager,gt_ceramic_dispatch_control.group_auditor')

    def _action_done(self):
        pending = self.filtered(lambda p: p.state != 'done')
        if not pending:
            return True
        sink = CompletionSink()
        with self.env.cr.savepoint():
            result = super(ShipmentPicking, pending.with_context(_gt_ceramic_capture_sink=sink,
                _gt_ceramic_done=_DONE, _gt_ceramic_batch=None))._action_done()
            for picking, doc, capture in sink.captures:
                self.env['gt.ceramic.shipment']._complete(picking, doc, capture)
                doc.concession_ids.filtered(lambda r: r.state == 'approved').sudo()._consume()
        return result

    def write(self, vals):
        if set(vals) & {'company_id', 'partner_id', 'location_id', 'location_dest_id', 'move_ids', 'move_line_ids', 'picking_type_id', 'state', 'date_done'}:
            done = self.filtered(lambda p: p.state == 'done')
            # Standard picking completion writes its actual completion timestamp
            # immediately after the move boundary creates the snapshot.
            protected = set(vals) - {'priority'}
            if done and protected and self.env['gt.ceramic.shipment'].sudo().search_count([('picking_id', 'in', done.ids)]):
                raise AccessError(_('Controlled completed deliveries cannot be reassigned or rewritten.'))
        if vals.get('state') == 'done':
            pending = self.filtered(lambda p: p.state != 'done')
            if pending.move_ids._ceramic_completion_pickings():
                raise AccessError(_('Use standard stock validation to complete ceramic deliveries.'))
        result = super().write(vals)
        if self.env.context.get('_gt_ceramic_done') is not _DONE and set(vals) & {'partner_id', 'company_id', 'location_id', 'location_dest_id', 'move_ids', 'move_line_ids'}:
            requests = self.ceramic_dispatch_ids.concession_ids.filtered(lambda r: r.state == 'approved')
            requests.filtered(lambda r: not r._valid_approval()).sudo()._invalidate()
        return result

    def action_ceramic_shipments(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'res_model': 'gt.ceramic.shipment', 'view_mode': 'list,form',
                'name': _('Completed Ceramic Shipments'), 'domain': [('picking_id', '=', self.id)]}

    def action_ceramic_packing_list(self):
        self.ensure_one()
        self.check_access('read')
        shipment = self.env['gt.ceramic.shipment'].search([('picking_id', '=', self.id)])
        if not shipment or self.state != 'done':
            raise ValidationError(_('An official packing list requires a controlled completed shipment.'))
        return shipment.action_packing_list()


class CompletedStockProtection(models.Model):
    _inherit = 'stock.move.line'

    def write(self, vals):
        if set(vals) & {'quantity', 'uom_id', 'lot_id', 'product_id', 'move_id', 'company_id', 'location_id',
                        'location_dest_id', 'package_id', 'result_package_id', 'state', 'date'}:
            done = self.filtered(lambda l: l.move_id.state == 'done')
            if done and self.env['gt.ceramic.shipment.line'].sudo().search_count([('move_id', 'in', done.move_id.ids)]):
                raise AccessError(_('Controlled completed stock evidence is immutable; use standard linked returns.'))
        result = super().write(vals)
        if self.env.context.get('_gt_ceramic_done') is not _DONE and set(vals) & {'quantity', 'uom_id', 'lot_id', 'product_id', 'move_id', 'location_id', 'location_dest_id', 'package_id', 'result_package_id', 'picked'}:
            requests = self.picking_id.ceramic_dispatch_ids.concession_ids.filtered(lambda r: r.state == 'approved')
            requests.filtered(lambda r: not r._valid_approval()).sudo()._invalidate()
        return result

    def unlink(self):
        if self.env['gt.ceramic.shipment.line'].sudo().search_count([('move_id', 'in', self.move_id.ids)]):
            raise AccessError(_('Controlled completed stock lines must be preserved.'))
        return super().unlink()
