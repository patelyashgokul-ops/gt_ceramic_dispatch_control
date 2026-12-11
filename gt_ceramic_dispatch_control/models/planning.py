# Copyright 2026 Golok Technology. License OPL-1.
from collections import defaultdict

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


class Planning(models.TransientModel):
    _name = 'gt.ceramic.planning'
    _description = 'Advisory Ceramic Availability and Customer History'

    sale_line_id = fields.Many2one('sale.order.line', required=True)
    requirement_id = fields.Many2one('gt.ceramic.requirement')
    move_id = fields.Many2one('stock.move')
    company_id = fields.Many2one(related='sale_line_id.company_id')
    product_id = fields.Many2one(related='sale_line_id.product_id')
    mode = fields.Selection([('availability', 'Lot Availability'), ('history', 'Previous Deliveries')], required=True, default='availability')
    warehouse_id = fields.Many2one('stock.warehouse', domain="[('company_id', '=', company_id)]")
    source_location_id = fields.Many2one('stock.location', domain="[('company_id', '=', company_id), ('usage', '=', 'internal')]")
    shipping_partner_id = fields.Many2one('res.partner', string='Optional Delivery Address')
    offset = fields.Integer(default=0)
    limit = fields.Integer(default=80)
    calculated_at = fields.Datetime(readonly=True)
    row_ids = fields.One2many('gt.ceramic.planning.row', 'wizard_id', readonly=True)
    selected_row_id = fields.Many2one('gt.ceramic.planning.row', domain="[('wizard_id', '=', id)]", string='Explicit Previous Delivery Selection')
    copy_mode = fields.Selection([('shade_calibre', 'Copy Shade and Calibre'), ('specific_lot', 'Copy Exact Lot')], default='shade_calibre')
    acknowledge_legacy = fields.Boolean('I acknowledge that shade/calibre are current lot metadata, not verified historical snapshots')
    eligible_only = fields.Boolean('Show Eligible Results Only')
    reason_filter = fields.Char('Reason Code Filter')

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        for rec in records:
            rec._authorize_source()
        return records

    def _authorize_source(self):
        self.ensure_one()
        self.check_access('read')
        line = self.sale_line_id
        line.ensure_one()
        line.check_access('read')
        line.order_id.check_access('read')
        if self.move_id:
            self.move_id.check_access('read')
            req = self.move_id.ceramic_requirement_id
            if not req or req.sale_line_id != line or (self.requirement_id and self.requirement_id != req):
                raise AccessError(_('The supplied move does not belong to this requirement.'))
        if line.company_id not in self.env.companies:
            raise AccessError(_('The sales company is not allowed.'))
        if self.requirement_id:
            self.requirement_id.check_access('read')
            if self.requirement_id.sale_line_id != line:
                raise AccessError(_('The supplied revision belongs to another sales line.'))
        if self.limit < 1 or self.limit > 200 or self.offset < 0:
            raise ValidationError(_('Use a page size from 1 to 200 and a non-negative offset.'))
        return line

    def _effective_requirement(self):
        return self.requirement_id or self.sale_line_id.ceramic_requirement_id or self.sale_line_id

    def _availability(self):
        line = self._authorize_source()
        if self.move_id and (self.move_id.restrict_partner_id or self.move_id.picking_id.owner_id):
            raise ValidationError(_('Owner-restricted delivery availability is not supported by this planner. Review the standard owner-specific inventory instead.'))
        line._validate_requirement()
        if not line.ceramic_controlled:
            raise ValidationError(_('No ceramic configuration exists for this company and product.'))
        req = self._effective_requirement()
        warehouse = self.warehouse_id or (self.move_id.picking_type_id.warehouse_id if self.move_id else line.order_id.warehouse_id)
        warehouse.ensure_one()
        warehouse.check_access('read')
        if warehouse.company_id != line.company_id:
            raise AccessError(_('Warehouse company does not match the requirement.'))
        source = self.source_location_id or (self.move_id.location_id if self.move_id else warehouse.lot_stock_id)
        source.check_access('read')
        if source.company_id != line.company_id or source.usage != 'internal' or not source.parent_path.startswith(warehouse.view_location_id.parent_path):
            raise AccessError(_('Choose an internal source location in the selected warehouse and company.'))
        if self.move_id and not source.parent_path.startswith(self.move_id.location_id.parent_path):
            raise AccessError(_('The scope must be inside the delivery source location.'))
        locations = self.env['stock.location'].search([('id', 'child_of', source.id), ('company_id', '=', line.company_id.id), ('usage', '=', 'internal')])
        domain = [('company_id', '=', line.company_id.id), ('product_id', '=', line.product_id.id),
                  ('location_id', 'in', locations.ids), ('owner_id', '=', False), ('lot_id', '!=', False)]
        # Standard quant records are the sole balance source. Read ACLs/rules apply.
        groups = self.env['stock.quant']._read_group(domain, ['lot_id'], ['quantity:sum', 'reserved_quantity:sum'])
        balances = {lot.id: (lot, onhand, reserved) for lot, onhand, reserved in groups}
        if req.ceramic_lot_id and req.ceramic_lot_id.id not in balances:
            balances[req.ceramic_lot_id.id] = (req.ceramic_lot_id, 0, 0)
        lot_ids = sorted(balances)[self.offset:self.offset + self.limit]
        metadata = self.env['gt.ceramic.lot.profile'].with_context(active_test=False).search([
            ('lot_id', 'in', lot_ids), ('company_id', '=', line.company_id.id)])
        by_lot = {m.lot_id.id: m for m in metadata}
        own_reserved = defaultdict(float)
        if req._name == 'gt.ceramic.requirement':
            reservations = self.env['stock.move.line']._read_group([
                ('move_id.ceramic_requirement_id', '=', req.id), ('state', 'in', ['assigned', 'partially_available']),
                ('company_id', '=', line.company_id.id), ('location_id', 'in', locations.ids),
                ('lot_id', 'in', lot_ids), ('owner_id', '=', False), ('picked', '=', False)],
                ['lot_id'], ['quantity_product_uom:sum'])
            own_reserved = {lot.id: qty for lot, qty in reservations}
        baseline = req._baseline() if req._name == 'gt.ceramic.requirement' else {'established': False}
        demand = (self.move_id.uom_id._compute_quantity(self.move_id.product_uom_qty, line.product_id.uom_id, round=False)
                  if self.move_id else line.product_uom_id._compute_quantity(line.product_uom_qty, line.product_id.uom_id, round=False))
        rows = []
        for lot_id in lot_ids:
            lot, onhand, reserved = balances[lot_id]
            lot.check_access('read')
            meta = by_lot.get(lot_id, self.env['gt.ceramic.lot.profile'])
            match = self.env['gt.ceramic.matching']._evaluate(req, lot, baseline, meta)
            free = max(0, onhand - reserved)
            own = min(max(0, own_reserved.get(lot_id, 0)), max(0, reserved))
            available = free + own
            sufficient = line.product_id.uom_id.compare(available, demand) >= 0
            info = {'source_location': source.display_name, 'warehouse': warehouse.display_name,
                    'on_hand': onhand, 'reserved': reserved, 'free': free, 'reserved_for_requirement': own,
                    'available_for_requirement': available, 'demand': demand, 'sufficient': sufficient,
                    'stock_reason_code': 'AVAILABLE' if sufficient else 'INSUFFICIENT_STOCK',
                    'production_batch': meta.production_batch if meta else False,
                    'production_date': str(meta.production_date) if meta and meta.production_date else False,
                    'advisory': True, **match}
            try:
                if req._name == 'gt.ceramic.requirement':
                    info['free_packaging'] = req.packaging(free)
                else:
                    info['free_packaging'] = line.ceramic_profile_id.normalize_quantity(free)
            except ValidationError as exc:
                info['packaging_error'] = str(exc)
            rows.append({'lot_id': lot_id, 'shade_id': meta.shade_id.id if meta else False,
                         'calibre_id': meta.calibre_id.id if meta else False, 'eligible': match['eligible'],
                         'reason_code': match['reason_code'], 'reason': match['reason'],
                         'on_hand': onhand, 'free': free, 'reserved': reserved, 'details': info})
        return rows

    @api.model
    def _validate_history_line(self, sale_line, history_line):
        sale_line.check_access('read')
        sale_line.order_id.check_access('read')
        history_line.ensure_one()
        history_line.check_access('read')
        move = history_line.move_id
        customer = sale_line.order_id.partner_id.commercial_partner_id
        if (history_line.state != 'done' or history_line.quantity <= 0 or
                history_line.company_id != sale_line.company_id or history_line.product_id != sale_line.product_id or
                history_line.location_dest_id.usage != 'customer' or history_line.location_id.usage == 'customer' or
                move.origin_returned_move_id or not history_line.lot_id or
                history_line.picking_id.partner_id.commercial_partner_id != customer):
            raise AccessError(_('Select a completed outbound delivery line for this commercial customer, product and company.'))

    def _history(self):
        line = self._authorize_source()
        customer = line.order_id.partner_id.commercial_partner_id
        domain = [('company_id', '=', line.company_id.id), ('product_id', '=', line.product_id.id),
                  ('state', '=', 'done'), ('quantity', '>', 0), ('location_dest_id.usage', '=', 'customer'),
                  ('location_id.usage', '!=', 'customer'), ('move_id.origin_returned_move_id', '=', False),
                  ('picking_id.partner_id.commercial_partner_id', '=', customer.id)]
        if self.shipping_partner_id:
            self.shipping_partner_id.check_access('read')
            if self.shipping_partner_id.commercial_partner_id != customer:
                raise AccessError(_('Delivery address belongs to another customer.'))
            domain.append(('picking_id.partner_id', '=', self.shipping_partner_id.id))
        lines = self.env['stock.move.line'].search(domain, order='date desc, id desc', limit=self.limit, offset=self.offset)
        metadata = self.env['gt.ceramic.lot.profile'].with_context(active_test=False).search([
            ('lot_id', 'in', lines.lot_id.ids), ('company_id', '=', line.company_id.id)])
        by_lot = {m.lot_id.id: m for m in metadata}
        return_lines = self.env['stock.move.line'].search([
            ('move_id.origin_returned_move_id', 'in', lines.move_id.ids), ('company_id', '=', line.company_id.id),
            ('state', '=', 'done'), ('location_id.usage', '=', 'customer')])
        returns = defaultdict(float)
        for rline in return_lines:
            returns[(rline.move_id.origin_returned_move_id.id, rline.lot_id.id)] += rline.quantity_product_uom
        totals = {(move.id, lot.id): qty for move, lot, qty in self.env['stock.move.line']._read_group([
            ('move_id', 'in', lines.move_id.ids), ('state', '=', 'done'), ('quantity', '>', 0)],
            ['move_id', 'lot_id'], ['quantity_product_uom:sum'])}
        rows = []
        for hline in lines:
            meta = by_lot.get(hline.lot_id.id)
            req = hline.move_id.ceramic_requirement_id
            qty = hline.quantity_product_uom
            key = (hline.move_id.id, hline.lot_id.id)
            returned = returns[key] * qty / totals[key] if totals[key] else 0
            info = {'sale_order': hline.move_id.sale_line_id.order_id.name,
                    'delivery': hline.picking_id.name, 'date': str(hline.date),
                    'shipping_address': hline.picking_id.partner_id.display_name, 'product': hline.product_id.display_name,
                    'gross_delivered': qty, 'linked_completed_returns': returned, 'net_delivered': qty - returned,
                    'production_batch': meta.production_batch if meta else False,
                    'metadata_reliability': 'CURRENT_METADATA_ONLY' if meta else 'UNKNOWN_METADATA',
                    'packaging_reliability': 'CONFIRMED_REQUIREMENT_SNAPSHOT' if req else ('CURRENT_CONFIGURATION_ESTIMATE' if line.ceramic_profile_id else 'UNKNOWN_PACKAGING'),
                    'limitation': 'Legacy history has no controlled completed shipment snapshot.'}
            try:
                info['packaging'] = req.packaging(qty) if req else line.ceramic_profile_id.normalize_quantity(qty)
            except (ValidationError, ValueError) as exc:
                info['packaging_error'] = str(exc)
            rows.append({'history_line_id': hline.id, 'lot_id': hline.lot_id.id,
                         'shade_id': meta.shade_id.id if meta else False, 'calibre_id': meta.calibre_id.id if meta else False,
                         'eligible': bool(meta and meta.metadata_complete and meta.active and meta.shade_id.active and meta.calibre_id.active),
                         'reason_code': 'CURRENT_METADATA_ONLY' if meta else 'UNKNOWN_METADATA',
                         'reason': _('Current lot metadata associated with historical delivery; explicit acknowledgement required.'), 'details': info})
        return rows

    def action_refresh(self):
        self.ensure_one()
        self._authorize_source()
        rows = self._availability() if self.mode == 'availability' else self._history()
        rows = [row for row in rows if (not self.eligible_only or row['eligible']) and
                (not self.reason_filter or row['reason_code'] == self.reason_filter)]
        self.row_ids.unlink()
        self.env['gt.ceramic.planning.row'].create([dict(row, wizard_id=self.id) for row in rows])
        self.write({'calculated_at': fields.Datetime.now(), 'selected_row_id': False})
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'res_id': self.id, 'view_mode': 'form', 'target': 'new'}

    def action_copy_history(self):
        self.ensure_one()
        line = self._authorize_source()
        line._authorize_requirements()
        row = self.selected_row_id
        row.check_access('read')
        if self.mode != 'history' or not row or row.wizard_id != self or not row.history_line_id:
            raise ValidationError(_('Explicitly select one historical delivery combination.'))
        self._validate_history_line(line, row.history_line_id)
        if not self.acknowledge_legacy:
            raise ValidationError(_('Acknowledge the current-metadata reliability limitation before copying.'))
        meta = self.env['gt.ceramic.lot.profile'].search([('lot_id', '=', row.history_line_id.lot_id.id), ('company_id', '=', line.company_id.id)], limit=1)
        if not meta or not meta.metadata_complete:
            raise ValidationError(_('Historical delivery has incomplete current ceramic metadata.'))
        vals = {'ceramic_policy': self.copy_mode, 'ceramic_shade_id': meta.shade_id.id,
                'ceramic_calibre_id': meta.calibre_id.id, 'ceramic_previous_line_id': row.history_line_id.id,
                'ceramic_lot_id': meta.lot_id.id if self.copy_mode == 'specific_lot' else False}
        if line.ceramic_requirement_id:
            action = line.action_ceramic_revise()
            action['context'].update({'default_' + k: v for k, v in vals.items()})
            return action
        line.write(vals)
        return {'type': 'ir.actions.act_window_close'}


class PlanningRow(models.TransientModel):
    _name = 'gt.ceramic.planning.row'
    _description = 'Time-sensitive Ceramic Planning Result'
    _rec_name = 'display_reference'
    _rec_names_search = ('lot_id.name', 'shade_id.code', 'calibre_id.code', 'history_line_id.picking_id.name')

    display_reference = fields.Char(compute='_compute_display_reference')

    def _compute_display_reference(self):
        for row in self:
            row.display_reference = '%s / %s / %s / %s' % (row.lot_id.name or _('Unknown Lot'),
                row.shade_id.display_name or _('Unknown Shade'), row.calibre_id.display_name or _('Unknown Calibre'),
                row.history_line_id.picking_id.name or row.reason_code)

    wizard_id = fields.Many2one('gt.ceramic.planning', required=True, ondelete='cascade')
    lot_id = fields.Many2one('stock.lot')
    shade_id = fields.Many2one('gt.ceramic.shade')
    calibre_id = fields.Many2one('gt.ceramic.calibre')
    history_line_id = fields.Many2one('stock.move.line')
    eligible = fields.Boolean()
    reason_code = fields.Char()
    reason = fields.Char()
    on_hand = fields.Float()
    reserved = fields.Float()
    free = fields.Float()
    details = fields.Json()
