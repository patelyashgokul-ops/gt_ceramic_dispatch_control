# Copyright 2026 Golok Technology. License OPL-1.
from collections import defaultdict

from odoo import _, fields, models
from odoo.exceptions import AccessError, ValidationError


class HistoricalBaseline(models.Model):
    _inherit = 'gt.ceramic.requirement'

    def _baselines(self, lines=None):
        if not self:
            return {}
        if lines is None:
            lines = self.env['stock.move.line'].search([
                ('move_id.sale_line_id', 'in', self.sale_line_id.ids), ('company_id', 'in', self.company_id.ids),
                ('state', '=', 'done'), ('location_dest_id.usage', '=', 'customer'),
                ('location_id.usage', '!=', 'customer'), ('move_id.origin_returned_move_id', '=', False), ('quantity', '>', 0)])
        result = super()._baselines(lines)
        snapshots = self.env['gt.ceramic.shipment.line'].search([
            ('sale_line_id', 'in', self.sale_line_id.ids), ('company_id', 'in', self.company_id.ids)])
        by_sale = defaultdict(lambda: self.env['gt.ceramic.shipment.line'])
        for snapshot in snapshots:
            by_sale[snapshot.sale_line_id.id] |= snapshot
        for requirement in self:
            selected = by_sale[requirement.sale_line_id.id]
            if not selected:
                continue
            actual = lines.filtered(lambda line: line.move_id.sale_line_id == requirement.sale_line_id)
            legacy = actual.filtered(lambda line: line.move_id not in selected.move_id)
            shades = selected.baseline_shade_id.ids
            calibres = selected.baseline_calibre_id.ids
            lots = selected.baseline_lot_id.ids
            conflict = bool(legacy)
            if requirement.ceramic_policy == 'shade_calibre':
                conflict |= len(shades) != 1 or len(calibres) != 1
            if requirement.ceramic_policy in ('single_lot', 'specific_lot'):
                conflict |= len(lots) != 1
            conflict |= bool(requirement.ceramic_shade_id and shades != requirement.ceramic_shade_id.ids)
            conflict |= bool(requirement.ceramic_calibre_id and calibres != requirement.ceramic_calibre_id.ids)
            conflict |= bool(requirement.ceramic_lot_id and lots != requirement.ceramic_lot_id.ids)
            result[requirement.id] = {'established': True, 'provisional': False, 'conflict': conflict,
                'lot_ids': lots, 'shade_ids': shades, 'calibre_ids': calibres,
                'reason_code': 'HISTORY_CONFLICT' if conflict else 'MATCH',
                'reliability': 'IMMUTABLE_COMPLETED_SHIPMENT_BASELINE',
                'limitation': 'Shipment-specific approved deviations do not replace the original matching requirement.'}
        return result


class HistoryPlanning(models.TransientModel):
    _inherit = 'gt.ceramic.planning'
    history_basis = fields.Selection([('requirement', 'Original matching requirement'),
                                     ('actual', 'Actual previous shipment')], string='Repeat-order Basis')

    def _history(self):
        rows = super()._history()
        stock_ids = [r['history_line_id'] for r in rows]
        operations = self.env['stock.move.line'].browse(stock_ids)
        snapshots = self.env['gt.ceramic.shipment.line'].search([
            ('move_id', 'in', operations.move_id.ids), ('lot_id', 'in', operations.lot_id.ids)])
        by_key = {(line.move_id.id, line.lot_id.id): line for line in snapshots}
        for row in rows:
            operation = self.env['stock.move.line'].browse(row['history_line_id'])
            snapshot = by_key.get((operation.move_id.id, operation.lot_id.id))
            if not snapshot:
                continue
            row['shade_id'], row['calibre_id'] = snapshot.shade_id.id, snapshot.calibre_id.id
            row['reason_code'] = 'VERIFIED_COMPLETED_SNAPSHOT'
            row['reason'] = _('Actual historical shipment values; explicitly select the intended repeat-order requirement.')
            row['details'].update({'metadata_reliability': 'IMMUTABLE_COMPLETED_SHIPMENT_SNAPSHOT',
                'packaging_reliability': 'IMMUTABLE_COMPLETED_SHIPMENT_SNAPSHOT',
                'production_batch': snapshot.batch, 'actual_shade': snapshot.shade,
                'actual_calibre': snapshot.calibre, 'original_required_shade': snapshot.expected_shade,
                'original_required_calibre': snapshot.expected_calibre, 'shipment_specific_concession': snapshot.with_concession,
                'limitation': 'An approved prior deviation is not an automatic new customer requirement.',
                'shipment_id': snapshot.shipment_id.id})
        return rows

    def action_copy_history(self):
        self.ensure_one()
        line = self._authorize_source()
        line._authorize_requirements()
        row = self.selected_row_id
        if self.mode != 'history' or not row or row.wizard_id != self or not row.history_line_id:
            raise ValidationError(_('Explicitly select the intended historical delivery combination.'))
        row.check_access('read')
        self._validate_history_line(line, row.history_line_id)
        frozen = self.env['gt.ceramic.shipment.line'].search([
            ('move_id', '=', row.history_line_id.move_id.id), ('lot_id', '=', row.history_line_id.lot_id.id)], limit=1)
        if not frozen:
            return super().action_copy_history()
        if frozen.with_concession and not self.history_basis:
            raise ValidationError(_('Choose original matching requirement or actual prior shipment explicitly. A previous concession is shipment-specific.'))
        if self.history_basis == 'requirement':
            shade, calibre, lot = frozen.baseline_shade_id, frozen.baseline_calibre_id, frozen.baseline_lot_id
        else:
            shade, calibre, lot = frozen.shade_id, frozen.calibre_id, frozen.lot_id
        for master in (shade, calibre, lot):
            master.check_access('read')
            if not master or master.company_id != line.company_id:
                raise ValidationError(_('Historical master references are no longer valid in this company.'))
        if not shade.active or not calibre.active:
            raise ValidationError(_('Select currently active shade and calibre masters for the new requirement.'))
        if self.copy_mode == 'specific_lot':
            metadata = self.env['gt.ceramic.lot.profile'].search([('lot_id', '=', lot.id), ('company_id', '=', line.company_id.id)], limit=1)
            if not metadata or not metadata.metadata_complete or metadata.shade_id != shade or metadata.calibre_id != calibre:
                raise ValidationError(_('The selected current lot does not match the chosen historical requirement basis.'))
        values = {'ceramic_policy': self.copy_mode, 'ceramic_shade_id': shade.id, 'ceramic_calibre_id': calibre.id,
            'ceramic_lot_id': lot.id if self.copy_mode == 'specific_lot' else False,
            'ceramic_previous_line_id': row.history_line_id.id}
        if line.ceramic_requirement_id:
            action = line.action_ceramic_revise()
            action['context'].update({'default_' + key: value for key, value in values.items()})
            return action
        line.write(values)
        return {'type': 'ir.actions.act_window_close'}


class CustomerHistory(models.Model):
    _inherit = 'res.partner'

    def action_ceramic_completed_history(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Ceramic Customer Batch History'),
            'res_model': 'gt.ceramic.shipment.line', 'view_mode': 'list,form',
            'domain': [('partner_id', '=', self.commercial_partner_id.id), ('company_id', 'in', self.env.companies.ids)]}


class LotHistory(models.Model):
    _inherit = 'stock.lot'

    def action_ceramic_completed_history(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Ceramic Lot Shipment History'),
            'res_model': 'gt.ceramic.shipment.line', 'view_mode': 'list,form', 'domain': [('lot_id', '=', self.id)]}


class ProductHistory(models.Model):
    _inherit = 'product.product'
    ceramic_control_profile_ids = fields.One2many('gt.ceramic.profile', 'product_id', context={'active_test': False},
        groups='gt_ceramic_dispatch_control.group_reader')

    def action_ceramic_configuration(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Ceramic Product Configuration'),
            'res_model': 'gt.ceramic.profile', 'view_mode': 'list,form',
            'domain': [('product_id', '=', self.id), ('company_id', 'in', self.env.companies.ids)]}

    def action_ceramic_completed_history(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Ceramic Product Shipments'),
            'res_model': 'gt.ceramic.shipment.line', 'view_mode': 'list,form', 'domain': [('product_id', '=', self.id)]}
