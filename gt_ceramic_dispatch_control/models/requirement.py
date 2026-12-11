# Copyright 2026 Golok Technology. License OPL-1.
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

POLICIES = [('shade_calibre', 'Same Shade and Calibre'), ('single_lot', 'Single Lot'),
            ('specific_lot', 'Specific Lot'), ('mixed', 'Explicit Mixed Lots Allowed')]
VALUES = ('ceramic_policy', 'ceramic_shade_id', 'ceramic_calibre_id', 'ceramic_lot_id',
          'ceramic_loose_allowed', 'ceramic_notes', 'ceramic_mixed_reason', 'ceramic_previous_line_id')


class RequirementValues(models.AbstractModel):
    _name = 'gt.ceramic.requirement.values'
    _description = 'Ceramic Requirement Values'

    ceramic_policy = fields.Selection(POLICIES, default='shade_calibre', string='Matching Policy')
    ceramic_shade_id = fields.Many2one('gt.ceramic.shade', string='Required Shade', ondelete='restrict', check_company=True,
                                     domain="[('company_id', '=', company_id), ('active', '=', True)]")
    ceramic_calibre_id = fields.Many2one('gt.ceramic.calibre', string='Required Calibre', ondelete='restrict', check_company=True,
                                       domain="[('company_id', '=', company_id), ('active', '=', True)]")
    ceramic_lot_id = fields.Many2one('stock.lot', string='Required Lot', ondelete='restrict', check_company=True,
                                   domain="[('product_id', '=', product_id), ('company_id', '=', company_id)]")
    ceramic_loose_allowed = fields.Boolean('Loose Pieces Allowed')
    ceramic_notes = fields.Text('Customer Requirements')
    ceramic_mixed_reason = fields.Text('Mixed Lot Business Reason')
    ceramic_previous_line_id = fields.Many2one('stock.move.line', string='Previous Delivery Line', ondelete='restrict', copy=False)

    def _requirement_values(self):
        self.ensure_one()
        return {key: self[key].id if self._fields[key].type == 'many2one' else self[key] for key in VALUES}


class CeramicRequirement(models.Model):
    _name = 'gt.ceramic.requirement'
    _inherit = 'gt.ceramic.requirement.values'
    _description = 'Confirmed Ceramic Requirement Revision'
    _rec_name = 'display_reference'
    _order = 'sale_line_id, revision desc'
    _check_company_auto = True

    display_reference = fields.Char(compute='_compute_reference')
    company_id = fields.Many2one('res.company', required=True, index=True, ondelete='restrict')
    sale_id = fields.Many2one('sale.order', required=True, index=True, ondelete='restrict', check_company=True)
    sale_line_id = fields.Many2one('sale.order.line', required=True, index=True, ondelete='restrict', check_company=True)
    product_id = fields.Many2one('product.product', required=True, ondelete='restrict', check_company=True)
    partner_id = fields.Many2one('res.partner', required=True, ondelete='restrict')
    profile_id = fields.Many2one('gt.ceramic.profile', required=True, ondelete='restrict', check_company=True)
    revision = fields.Integer(required=True)
    snapshot = fields.Text(required=True)
    confirmed_at = fields.Datetime(required=True)
    confirmed_by = fields.Many2one('res.users', required=True, ondelete='restrict')
    previous_id = fields.Many2one('gt.ceramic.requirement', ondelete='restrict', check_company=True)
    status = fields.Selection([('confirmed', 'Confirmed')], required=True, default='confirmed')
    change_reason = fields.Text()
    move_ids = fields.One2many('stock.move', 'ceramic_requirement_id')
    baseline = fields.Json(compute='_compute_baseline')
    _revision_unique = models.Constraint('UNIQUE(sale_line_id, revision)', 'Revision numbers must be unique per sales line.')
    _revision_positive = models.Constraint('CHECK(revision > 0)', 'Revision must be positive.')

    @api.depends('sale_id.name', 'revision')
    def _compute_reference(self):
        for rec in self:
            rec.display_reference = '%s / %s / R%s' % (rec.sale_id.name, rec.sale_line_id.id, rec.revision)

    def _compute_baseline(self):
        baselines = self._baselines()
        for rec in self:
            rec.baseline = baselines[rec.id]

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Requirement revisions are created only by sales confirmation or the controlled update action.'))

    def write(self, vals):
        raise AccessError(_('Confirmed requirement revisions are immutable. Use the controlled update action.'))

    def unlink(self):
        raise AccessError(_('Confirmed requirement revisions must be preserved.'))

    def _outbound_lines(self):
        self.ensure_one()
        return self.env['stock.move.line'].search([
            ('move_id.sale_line_id', '=', self.sale_line_id.id), ('company_id', '=', self.company_id.id),
            ('state', '=', 'done'), ('location_dest_id.usage', '=', 'customer'),
            ('location_id.usage', '!=', 'customer'), ('move_id.origin_returned_move_id', '=', False), ('quantity', '>', 0)])

    def _baseline(self):
        """Resolve planning history; final dispatch rechecks it under company locking."""
        self.ensure_one()
        return self._baselines()[self.id]

    def _baselines(self, lines=None):
        """Batch across requirement revisions; query only relevant completed sales lines."""
        if not self:
            return {}
        self.check_access('read')
        if lines is None:
            lines = self.env['stock.move.line'].search([
                ('move_id.sale_line_id', 'in', self.sale_line_id.ids), ('company_id', 'in', self.company_id.ids),
                ('state', '=', 'done'), ('location_dest_id.usage', '=', 'customer'),
                ('location_id.usage', '!=', 'customer'), ('move_id.origin_returned_move_id', '=', False), ('quantity', '>', 0)])
        metadata = self.env['gt.ceramic.lot.profile'].with_context(active_test=False).search([
            ('lot_id', 'in', lines.lot_id.ids), ('company_id', 'in', self.company_id.ids)])
        by_lot = {(m.company_id.id, m.lot_id.id): m for m in metadata}
        by_line = {}
        for line in lines:
            key = line.move_id.sale_line_id.id
            by_line.setdefault(key, self.env['stock.move.line'])
            by_line[key] |= line
        return {req.id: req._resolve_baseline(by_line.get(req.sale_line_id.id, self.env['stock.move.line']), by_lot) for req in self}

    def _resolve_baseline(self, lines, by_lot):
        if not lines:
            return {'established': False, 'conflict': False, 'provisional': True, 'lot_ids': []}
        metadata = self.env['gt.ceramic.lot.profile']
        conflict = False
        for line in lines:
            meta = by_lot.get((self.company_id.id, line.lot_id.id))
            if not line.move_id.ceramic_requirement_id:
                conflict = True
            if not meta or not meta.metadata_complete:
                conflict = True
            else:
                metadata |= meta
        shades = set(metadata.shade_id.ids)
        calibres = set(metadata.calibre_id.ids)
        lots = lines.lot_id.ids
        if self.ceramic_policy == 'shade_calibre':
            conflict |= len(shades) != 1 or len(calibres) != 1
        if self.ceramic_policy in ('single_lot', 'specific_lot'):
            conflict |= len(lots) != 1
        conflict |= bool(self.ceramic_shade_id and shades != {self.ceramic_shade_id.id})
        conflict |= bool(self.ceramic_calibre_id and calibres != {self.ceramic_calibre_id.id})
        conflict |= bool(self.ceramic_lot_id and set(lots) != {self.ceramic_lot_id.id})
        return {'established': True, 'provisional': False, 'conflict': bool(conflict),
                'lot_ids': lots, 'shade_ids': sorted(shades), 'calibre_ids': sorted(calibres),
                'reason_code': 'HISTORY_CONFLICT' if conflict else 'MATCH',
                'reliability': 'Legacy history uses current lot metadata; no controlled completed shipment snapshot is available.'}

    def evaluate_lot(self, lot):
        self.ensure_one()
        self.check_access('read')
        if isinstance(lot, int):
            lot = self.env['stock.lot'].browse(lot)
        lot.ensure_one()
        lot.check_access('read')
        return self.env['gt.ceramic.matching']._evaluate(self, lot, self._baseline())

    def packaging(self, quantity, uom=None):
        self.ensure_one()
        self.check_access('read')
        return self.profile_id._normalize_snapshot(self.snapshot, quantity, uom)

    def action_availability(self):
        self.ensure_one()
        self.check_access('read')
        return self.sale_line_id._planning_action('availability', requirement=self)


class Matching(models.AbstractModel):
    _name = 'gt.ceramic.matching'
    _description = 'Central Ceramic Lot Matching Service'

    def _evaluate(self, requirement, lot, baseline=None, metadata=None):
        baseline = baseline or {'established': False}
        code, reason = 'MATCH', _('Eligible metadata match; availability remains advisory.')
        if metadata is None:
            metadata = self.env['gt.ceramic.lot.profile'].with_context(active_test=False).search([
                ('lot_id', '=', lot.id), ('company_id', '=', requirement.company_id.id)], limit=1)
        if lot.company_id != requirement.company_id:
            code, reason = 'COMPANY_MISMATCH', _('Lot belongs to another company.')
        elif lot.product_id != requirement.product_id:
            code, reason = 'PRODUCT_MISMATCH', _('Lot belongs to another product.')
        elif not metadata or not metadata.metadata_complete:
            code, reason = 'MISSING_LOT_METADATA', _('Complete ceramic lot metadata is required.')
        elif not metadata.active or not metadata.shade_id.active or not metadata.calibre_id.active:
            code, reason = 'ARCHIVED_METADATA', _('Lot classification or master data is archived.')
        elif baseline.get('conflict'):
            code, reason = 'HISTORY_CONFLICT', _('Completed shipment history cannot establish a consistent baseline.')
        elif requirement.ceramic_shade_id and metadata.shade_id != requirement.ceramic_shade_id:
            code, reason = 'SHADE_MISMATCH', _('Lot does not match the required shade.')
        elif requirement.ceramic_calibre_id and metadata.calibre_id != requirement.ceramic_calibre_id:
            code, reason = 'CALIBRE_MISMATCH', _('Lot does not match the required calibre.')
        elif requirement.ceramic_lot_id and lot != requirement.ceramic_lot_id:
            code, reason = 'SPECIFIC_LOT_MISMATCH', _('Lot does not match the explicitly required lot.')
        elif baseline.get('established') and requirement.ceramic_policy == 'single_lot' and lot.id not in baseline['lot_ids']:
            code, reason = 'SINGLE_LOT_MISMATCH', _('Lot differs from the completed delivery commitment.')
        elif baseline.get('established') and requirement.ceramic_policy == 'shade_calibre' and metadata.shade_id.id not in baseline['shade_ids']:
            code, reason = 'SHADE_MISMATCH', _('Lot differs from the completed delivery shade.')
        elif baseline.get('established') and requirement.ceramic_policy == 'shade_calibre' and metadata.calibre_id.id not in baseline['calibre_ids']:
            code, reason = 'CALIBRE_MISMATCH', _('Lot differs from the completed delivery calibre.')
        return {'eligible': code == 'MATCH', 'reason_code': code, 'reason': reason,
                'requirement_id': requirement.id if requirement._name == 'gt.ceramic.requirement' else False,
                'lot_id': lot.id, 'provisional': not baseline.get('established', False)}
