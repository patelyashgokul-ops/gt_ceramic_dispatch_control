# Copyright 2026 Golok Technology. License OPL-1.
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .requirement import VALUES


class RevisionWizard(models.TransientModel):
    _name = 'gt.ceramic.revision.wizard'
    _inherit = 'gt.ceramic.requirement.values'
    _description = 'Controlled Ceramic Requirement Update'
    _check_company_auto = True

    sale_line_id = fields.Many2one('sale.order.line', required=True)
    company_id = fields.Many2one(related='sale_line_id.company_id')
    product_id = fields.Many2one(related='sale_line_id.product_id')
    reason = fields.Text(required=True)
    preview = fields.Json(compute='_compute_preview')
    expected_requirement_id = fields.Many2one('gt.ceramic.requirement', readonly=True)

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            line = self.env['sale.order.line'].browse(vals.get('sale_line_id') or self.env.context.get('default_sale_line_id'))
            line.ensure_one()
            line._authorize_requirements()
            vals['expected_requirement_id'] = line.ceramic_requirement_id.id
        return super().create(vals_list)

    def _compute_preview(self):
        for wizard in self:
            line = wizard.sale_line_id
            line._authorize_requirements()
            old = line.ceramic_requirement_id
            moves = line.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
            moves.check_access('read')
            wizard.preview = {'existing': old._requirement_values() if old else {},
                              'proposed': wizard._requirement_values(),
                              'changed_fields': [k for k in VALUES if old and wizard[k] != old[k]],
                              'open_move_ids': moves.ids,
                              'reservations': [{'move': m.id, 'lot_ids': m.move_line_ids.lot_id.ids,
                                                'quantity': m.quantity} for m in moves],
                              'completed_delivery_ids': old._outbound_lines().picking_id.ids if old else []}

    def action_apply(self):
        self.ensure_one()
        self.check_access('write')
        line = self.sale_line_id
        line._authorize_requirements()
        with self.env.cr.savepoint():
            # Serialize requirement propagation against physical inspection.
            from .dispatch import lock_companies
            lock_companies(self.env, line.company_id.ids)
            line._lock_requirement()
            old = line.ceramic_requirement_id
            if not old or old != self.expected_requirement_id:
                raise ValidationError(_('The requirement changed. Reopen this update action.'))
            if not (self.reason or '').strip():
                raise ValidationError(_('A reason for change is required.'))
            values = self._requirement_values()
            changed = {key for key in VALUES if values[key] != old._requirement_values()[key]}
            if old._requirement_values() == values:
                return {'type': 'ir.actions.act_window_close'}
            if old._outbound_lines():
                raise ValidationError(_('Completed deliveries preserve this requirement baseline. Keep confirmed requirements intact and use a shipment-specific concession for eligible customer deviations.'))
            from .sale_requirement import SaleLine
            super(SaleLine, line).write(values)
            line._validate_requirement(new_references=changed)
            revision = line._confirm_requirement(self.reason)
            moves = self.env['stock.move'].search([('ceramic_requirement_id', '=', old.id), ('state', 'not in', ['done', 'cancel'])])
            moves.check_access('write')
            # Only the reference changes. No unreservation, reservation or lot replacement.
            from .stock_requirement import StockMove
            super(StockMove, moves).write({'ceramic_requirement_id': revision.id})
        return {'type': 'ir.actions.act_window_close'}
