# Copyright 2026 Golok Technology. License OPL-1.
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .requirement import POLICIES


class StockRule(models.Model):
    _inherit = 'stock.rule'

    def _get_custom_move_fields(self):
        return super()._get_custom_move_fields() + ['ceramic_requirement_id']


class StockMove(models.Model):
    _inherit = 'stock.move'

    ceramic_requirement_id = fields.Many2one('gt.ceramic.requirement', copy=True, index=True,
                                            ondelete='restrict', check_company=True, readonly=True)
    ceramic_outbound = fields.Boolean(compute='_compute_ceramic_outbound')
    ceramic_summary = fields.Json(compute='_compute_ceramic_summary')
    ceramic_policy = fields.Selection(POLICIES, compute='_compute_ceramic_requirement_fields', compute_sudo=False)
    ceramic_shade_id = fields.Many2one('gt.ceramic.shade', compute='_compute_ceramic_requirement_fields', compute_sudo=False)
    ceramic_calibre_id = fields.Many2one('gt.ceramic.calibre', compute='_compute_ceramic_requirement_fields', compute_sudo=False)
    ceramic_lot_id = fields.Many2one('stock.lot', compute='_compute_ceramic_requirement_fields', compute_sudo=False)
    ceramic_ordered_qty = fields.Float('Ordered Stock Units', compute='_compute_ceramic_summary')
    ceramic_gross_qty = fields.Float('Gross Delivered Units', compute='_compute_ceramic_summary')
    ceramic_returned_qty = fields.Float('Completed Return Units', compute='_compute_ceramic_summary')
    ceramic_net_qty = fields.Float('Net Delivered Units', compute='_compute_ceramic_summary')
    ceramic_remaining_qty = fields.Float('Remaining Requirement Units', compute='_compute_ceramic_summary')
    ceramic_full_boxes = fields.Integer('Demand Full Boxes', compute='_compute_ceramic_summary')
    ceramic_loose_pieces = fields.Integer('Demand Loose Pieces', compute='_compute_ceramic_summary')
    ceramic_area_sqm = fields.Float('Demand Area (m²)', compute='_compute_ceramic_summary')
    ceramic_area_sqft = fields.Float('Demand Area (ft²)', compute='_compute_ceramic_summary')
    ceramic_estimated_pallets = fields.Float('Estimated Box-based Pallets', compute='_compute_ceramic_summary')
    ceramic_packaging_valid = fields.Boolean(compute='_compute_ceramic_summary')

    @api.depends('ceramic_requirement_id')
    @api.depends_context('uid')
    def _compute_ceramic_requirement_fields(self):
        requirements = self.ceramic_requirement_id
        if requirements:
            # Standard sale_stock grants salespeople broad stock.move access.
            # Explicitly check the source instead of sudo-computed related fields.
            requirements.check_access('read')
        for move in self:
            req = move.ceramic_requirement_id
            for key in ('ceramic_policy', 'ceramic_shade_id', 'ceramic_calibre_id', 'ceramic_lot_id'):
                move[key] = req[key] if req else False

    @api.depends('ceramic_requirement_id', 'location_dest_id.usage', 'location_id.usage', 'origin_returned_move_id')
    def _compute_ceramic_outbound(self):
        for move in self:
            move.ceramic_outbound = bool(move.ceramic_requirement_id and move.location_dest_id.usage == 'customer'
                                        and move.location_id.usage != 'customer' and not move.origin_returned_move_id)

    @api.depends_context('uid')
    def _compute_ceramic_summary(self):
        requirements = self.ceramic_requirement_id
        if requirements:
            requirements.check_access('read')
        lines = self.env['stock.move.line'].search([
            ('move_id.sale_line_id', 'in', requirements.sale_line_id.ids), ('company_id', 'in', requirements.company_id.ids),
            ('state', '=', 'done'), ('location_dest_id.usage', '=', 'customer'),
            ('location_id.usage', '!=', 'customer'), ('move_id.origin_returned_move_id', '=', False), ('quantity', '>', 0)]) if requirements else self.env['stock.move.line']
        returns = self.env['stock.move.line'].search([
            ('move_id.origin_returned_move_id', 'in', lines.move_id.ids), ('state', '=', 'done'),
            ('location_id.usage', '=', 'customer'), ('company_id', 'in', requirements.company_id.ids)]) if lines else self.env['stock.move.line']
        baselines = requirements._baselines(lines)
        gross_by_line, returned_by_line = {}, {}
        for history in lines:
            key = history.move_id.sale_line_id.id
            gross_by_line[key] = gross_by_line.get(key, 0) + history.quantity_product_uom
        for history in returns:
            key = history.move_id.origin_returned_move_id.sale_line_id.id
            returned_by_line[key] = returned_by_line.get(key, 0) + history.quantity_product_uom
        for move in self:
            move.ceramic_ordered_qty = move.ceramic_gross_qty = move.ceramic_returned_qty = move.ceramic_net_qty = 0
            move.ceramic_remaining_qty = move.ceramic_full_boxes = move.ceramic_loose_pieces = 0
            move.ceramic_area_sqm = move.ceramic_area_sqft = move.ceramic_estimated_pallets = 0
            move.ceramic_packaging_valid = False
            req = move.ceramic_requirement_id
            if not req:
                move.ceramic_summary = False
                continue
            unit = move.product_id.uom_id
            gross = gross_by_line.get(req.sale_line_id.id, 0)
            returned = returned_by_line.get(req.sale_line_id.id, 0)
            demand = move.uom_id._compute_quantity(move.product_uom_qty, unit, round=False)
            ordered = req.sale_line_id.product_uom_id._compute_quantity(req.sale_line_id.product_uom_qty, unit, round=False)
            summary = {'sale_order': req.sale_id.name, 'customer': req.partner_id.display_name,
                       'product': move.product_id.display_name, 'revision': req.revision,
                       'policy': req.ceramic_policy, 'shade': req.ceramic_shade_id.display_name or False,
                       'calibre': req.ceramic_calibre_id.display_name or False, 'lot': req.ceramic_lot_id.name or False,
                       'ordered': ordered, 'delivery_demand': demand, 'gross_delivered': gross,
                       'returned': returned, 'net_delivered': gross - returned,
                       'remaining': max(0, ordered - (gross - returned)), 'baseline': baselines[req.id]}
            move.ceramic_ordered_qty = ordered
            move.ceramic_gross_qty = gross
            move.ceramic_returned_qty = returned
            move.ceramic_net_qty = gross - returned
            move.ceramic_remaining_qty = summary['remaining']
            try:
                packaging = req.packaging(demand)
                summary['demand_packaging'] = packaging
                move.ceramic_full_boxes = packaging['full_boxes']
                move.ceramic_loose_pieces = packaging['loose_pieces']
                move.ceramic_area_sqm = packaging['area_sqm']
                move.ceramic_area_sqft = packaging['area_sqft']
                move.ceramic_estimated_pallets = packaging['estimated_box_based_pallets']
                move.ceramic_packaging_valid = True
            except ValidationError as exc:
                summary['packaging_error'] = str(exc)
            move.ceramic_summary = summary

    @api.constrains('ceramic_requirement_id', 'company_id', 'product_id', 'sale_line_id')
    def _check_ceramic_requirement(self):
        for move in self.filtered('ceramic_requirement_id'):
            req = move.ceramic_requirement_id
            req.check_access('read')
            if req.company_id != move.company_id or req.product_id != move.product_id or (move.sale_line_id and req.sale_line_id != move.sale_line_id):
                raise ValidationError(_('Stock move does not belong to this ceramic requirement.'))

    def write(self, vals):
        if 'ceramic_requirement_id' in vals and any(m.ceramic_requirement_id.id != vals['ceramic_requirement_id'] for m in self):
            raise AccessError(_('Use the controlled sales requirement revision action to change move requirements.'))
        return super().write(vals)

    def _prepare_procurement_values(self):
        values = super()._prepare_procurement_values()
        if self.ceramic_requirement_id:
            values['ceramic_requirement_id'] = self.ceramic_requirement_id.id
        return values

    @api.model
    def _prepare_merge_moves_distinct_fields(self):
        return super()._prepare_merge_moves_distinct_fields() + ['ceramic_requirement_id']

    def action_ceramic_availability(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Matching Ceramic Lots'),
            'res_model': 'gt.ceramic.planning', 'view_mode': 'form', 'target': 'new',
            'context': {'default_sale_line_id': self.ceramic_requirement_id.sale_line_id.id,
                        'default_requirement_id': self.ceramic_requirement_id.id,
                        'default_move_id': self.id, 'default_mode': 'availability'}}


class StockPicking(models.Model):
    _inherit = 'stock.picking'

    ceramic_move_ids = fields.Many2many('stock.move', compute='_compute_ceramic_moves', string='Ceramic Requirements')

    @api.depends('move_ids.ceramic_requirement_id')
    def _compute_ceramic_moves(self):
        for picking in self:
            picking.ceramic_move_ids = picking.move_ids.filtered('ceramic_requirement_id')

    def _prepare_return_move_default_values(self, move_id):
        vals = super()._prepare_return_move_default_values(move_id)
        vals['ceramic_requirement_id'] = move_id.ceramic_requirement_id.id
        return vals
