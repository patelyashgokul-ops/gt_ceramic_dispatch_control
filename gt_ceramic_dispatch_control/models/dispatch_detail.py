# Copyright 2026 Golok Technology. License OPL-1.
import json
from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from .common import number


class Detail(models.AbstractModel):
    _name = 'gt.ceramic.dispatch.detail'
    _description = 'Protected Inspection Detail'
    _check_company_auto = True
    dispatch_id = fields.Many2one('gt.ceramic.dispatch', required=True, ondelete='restrict', index=True, check_company=True)
    company_id = fields.Many2one(related='dispatch_id.company_id', store=True, index=True)

    def _editing(self):
        for rec in self:
            rec.dispatch_id._lock()
            rec.dispatch_id._authorize('warehouse_operator')
            if rec.dispatch_id.state not in ('draft', 'preparing') or not rec.dispatch_id.is_current:
                raise AccessError(_('Submitted evidence is protected; create a correction revision.'))

    @api.model_create_multi
    def create(self, vals_list):
        cleaned = []
        for vals in vals_list:
            if 'company_id' in vals:
                raise AccessError(_('Company is derived from the parent verification.'))
            dispatch = self.env['gt.ceramic.dispatch'].browse(vals.get('dispatch_id'))
            dispatch.ensure_one()
            dispatch._lock()
            dispatch._authorize('warehouse_operator')
            if dispatch.state not in ('draft', 'preparing') or not dispatch.is_current:
                raise AccessError(_('Only current preparation evidence can be created.'))
            cleaned.append(dict(vals, company_id=dispatch.company_id.id))
        return super().create(cleaned)

    def write(self, vals):
        self._editing()
        if set(vals) & {'dispatch_id', 'company_id'}:
            raise AccessError(_('Evidence cannot be reassigned.'))
        return super().write(vals)

    def unlink(self):
        self._editing()
        return super().unlink()


class PlanLine(models.Model):
    _name = 'gt.ceramic.dispatch.line'
    _inherit = 'gt.ceramic.dispatch.detail'
    _description = 'Trusted Prepared Ceramic Execution Bucket'
    _rec_name = 'lot_id'
    move_id = fields.Many2one('stock.move', required=True, ondelete='restrict', check_company=True)
    move_line_ids = fields.Many2many('stock.move.line')
    requirement_id = fields.Many2one('gt.ceramic.requirement', required=True, index=True, ondelete='restrict', check_company=True)
    product_id = fields.Many2one('product.product', required=True, ondelete='restrict', check_company=True)
    lot_id = fields.Many2one('stock.lot', ondelete='restrict', check_company=True)
    shade = fields.Char()
    calibre = fields.Char()
    batch = fields.Char()
    quantity = fields.Float(digits='Product Unit')
    boxes = fields.Integer()
    loose = fields.Integer()
    area_sqm = fields.Float()
    area_sqft = fields.Float()
    estimated_pallets = fields.Float()
    packaging_snapshot = fields.Text(required=True)
    observed_quantity = fields.Float(compute='_compute_observed')
    difference = fields.Float(compute='_compute_observed')
    reconciliation = fields.Selection([('match', 'Match'), ('difference', 'Difference')], compute='_compute_observed')

    def _compute_observed(self):
        for line in self:
            line.observed_quantity = sum(line.dispatch_id.observation_ids.filtered(lambda o: o.line_id == line).mapped('quantity'))
            line.difference = line.observed_quantity - line.quantity
            line.reconciliation = 'difference' if line.difference else 'match'

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Planning lines originate only from trusted stock operations.'))

    def _create_plan(self, vals_list):
        return super(Detail, self).create(vals_list)

    def write(self, vals):
        raise AccessError(_('Prepared quantities and traceability are protected.'))

    def unlink(self):
        raise AccessError(_('Prepared planning evidence must be preserved.'))


class Observation(models.Model):
    _name = 'gt.ceramic.dispatch.observation'
    _inherit = 'gt.ceramic.dispatch.detail'
    _description = 'Operator Observation and Independent Inspector Recount'
    line_id = fields.Many2one('gt.ceramic.dispatch.line', check_company=True, ondelete='restrict',
                              domain="[('dispatch_id', '=', dispatch_id)]")
    product_id = fields.Many2one('product.product', check_company=True, ondelete='restrict')
    lot_id = fields.Many2one('stock.lot', check_company=True, ondelete='restrict', domain="[('product_id', '=', product_id), ('company_id', '=', company_id)]")
    raw_product = fields.Char(string='Unresolved Product Identifier')
    raw_lot = fields.Char(string='Unresolved Lot Identifier')
    shade = fields.Char(string='Observed Shade')
    calibre = fields.Char(string='Observed Calibre')
    batch = fields.Char(string='Observed Manufacturer Batch')
    pallet_id = fields.Many2one('gt.ceramic.dispatch.pallet', ondelete='restrict', check_company=True,
                                domain="[('dispatch_id', '=', dispatch_id)]")
    boxes = fields.Integer(string='Observed Full Boxes')
    loose = fields.Integer(string='Observed Loose Pieces')
    packaging_snapshot = fields.Text(readonly=True)
    quantity = fields.Float(readonly=True, digits='Product Unit')
    total_pieces = fields.Integer(readonly=True)
    area_sqm = fields.Float(readonly=True)
    area_sqft = fields.Float(readonly=True)
    recorded_by = fields.Many2one('res.users', readonly=True)
    recorded_at = fields.Datetime(readonly=True)
    notes = fields.Text()
    evidence_id = fields.Many2one('ir.attachment', ondelete='restrict')
    inspector_boxes = fields.Integer(string='Inspector Full Boxes')
    inspector_loose = fields.Integer(string='Inspector Loose Pieces')
    inspector_shade = fields.Char()
    inspector_calibre = fields.Char()
    inspector_batch = fields.Char()
    inspector_product_id = fields.Many2one('product.product', check_company=True)
    inspector_lot_id = fields.Many2one('stock.lot', check_company=True)
    inspection_notes = fields.Text()
    reviewed_by = fields.Many2one('res.users', readonly=True)
    reviewed_at = fields.Datetime(readonly=True)
    confirm_recount = fields.Boolean(string='Confirm My Independent Recount', store=False)

    def _normalized(self, vals, original=None):
        def value(key, default=False):
            return vals.get(key, original[key].id if original and self._fields[key].type == 'many2one' else (original[key] if original else default))
        boxes = number(self.env, value('boxes', 0), _('Full boxes'), integer=True)
        loose = number(self.env, value('loose', 0), _('Loose pieces'), integer=True)
        dispatch = self.env['gt.ceramic.dispatch'].browse(value('dispatch_id'))
        line = self.env['gt.ceramic.dispatch.line'].browse(value('line_id'))
        product = self.env['product.product'].browse(value('product_id'))
        lot = self.env['stock.lot'].browse(value('lot_id'))
        pallet = self.env['gt.ceramic.dispatch.pallet'].browse(value('pallet_id'))
        for record in (line, product, lot, pallet):
            if record:
                record.check_access('read')
        if (line and (line.dispatch_id != dispatch or line.product_id != product)) or (pallet and pallet.dispatch_id != dispatch):
            raise ValidationError(_('Observation references must belong to the same dispatch and product.'))
        if lot and (lot.product_id != product or lot.company_id != dispatch.company_id):
            raise ValidationError(_('Observed lot must belong to the observed product and dispatch company.'))
        if product.company_id and product.company_id != dispatch.company_id:
            raise ValidationError(_('Observed product belongs to another company.'))
        if not product and not value('raw_product'):
            raise ValidationError(_('Record a product or the unresolved printed identifier.'))
        evidence = self.env['ir.attachment'].browse(value('evidence_id'))
        if evidence:
            evidence.check_access('read')
            if evidence.res_model != 'gt.ceramic.dispatch' or evidence.res_id != dispatch.id or evidence.public or evidence.access_token:
                raise AccessError(_('Evidence must be private and attached to this dispatch.'))
        result = {'boxes': boxes, 'loose': loose, 'quantity': 0, 'total_pieces': 0,
                  'area_sqm': 0, 'area_sqft': 0, 'packaging_snapshot': False}
        if line:
            data = json.loads(line.packaging_snapshot)
            if loose and (not line.requirement_id.ceramic_loose_allowed or not data['loose_pieces_allowed'] or data['stock_mode'] == 'box'):
                raise ValidationError(_('Confirmed configuration/customer requirements prohibit loose pieces.'))
            quantity = boxes * data['pieces_per_box'] + loose if data['stock_mode'] == 'piece' else boxes
            packaging = line.requirement_id.packaging(quantity)
            if loose >= data['pieces_per_box']:
                raise ValidationError(_('Loose pieces must be fewer than pieces per box.'))
            result.update(quantity=quantity, total_pieces=packaging['total_pieces'], area_sqm=packaging['area_sqm'],
                          area_sqft=packaging['area_sqft'], packaging_snapshot=line.packaging_snapshot)
        return result

    @api.model_create_multi
    def create(self, vals_list):
        protected = {'recorded_by', 'recorded_at', 'quantity', 'total_pieces', 'area_sqm', 'area_sqft', 'packaging_snapshot',
                     'reviewed_by', 'reviewed_at', 'confirm_recount', 'inspection_notes'}
        cleaned = []
        for vals in vals_list:
            if set(vals) & protected or any(k.startswith('inspector_') for k in vals):
                raise AccessError(_('Observation provenance, calculations and inspector fields are protected.'))
            vals = dict(vals)
            dispatch = self.env['gt.ceramic.dispatch'].browse(vals.get('dispatch_id'))
            dispatch._lock()
            vals.update(self._normalized(vals), recorded_by=self.env.uid, recorded_at=fields.Datetime.now(),
                        reviewed_by=False, reviewed_at=False, inspector_boxes=0, inspector_loose=0,
                        inspector_shade=False, inspector_calibre=False, inspector_batch=False,
                        inspector_product_id=False, inspector_lot_id=False, inspection_notes=False)
            cleaned.append(vals)
        return super().create(cleaned)

    def write(self, vals):
        if 'confirm_recount' in vals or any(k.startswith('inspector_') for k in vals) or 'inspection_notes' in vals:
            allowed = {'confirm_recount', 'inspector_boxes', 'inspector_loose', 'inspector_shade', 'inspector_calibre', 'inspector_batch', 'inspector_product_id', 'inspector_lot_id', 'inspection_notes'}
            if set(vals) - allowed:
                raise AccessError(_('Operator evidence cannot be changed during recount.'))
            for rec in self:
                rec.dispatch_id._lock()
                rec.dispatch_id._inspector()
                if rec.dispatch_id.state != 'awaiting_inspection' or rec.reviewed_by:
                    raise AccessError(_('Only unreviewed submitted observations can receive a recount.'))
                values = dict(vals)
                values.pop('confirm_recount', None)
                for key in ('inspector_boxes', 'inspector_loose'):
                    if key in values:
                        values[key] = number(self.env, values[key], key, integer=True)
                if vals.get('confirm_recount'):
                    if not {'inspector_boxes', 'inspector_loose', 'inspector_shade', 'inspector_calibre', 'inspector_batch', 'inspector_product_id', 'inspector_lot_id'} <= set(vals):
                        raise ValidationError(_('Explicitly enter the independent counts and printed codes before confirming recount.'))
                    product = self.env['product.product'].browse(vals['inspector_product_id'])
                    lot = self.env['stock.lot'].browse(vals['inspector_lot_id'])
                    product.check_access('read')
                    lot.check_access('read')
                    if not product or (product.company_id and product.company_id != rec.company_id) or (lot and (lot.product_id != product or lot.company_id != rec.company_id)):
                        raise ValidationError(_('Inspector product/lot must belong to the dispatch company and each other.'))
                    if product == rec.product_id and rec.line_id:
                        rec._normalized({'boxes': values.get('inspector_boxes', rec.inspector_boxes),
                                         'loose': values.get('inspector_loose', rec.inspector_loose)}, rec)
                    values.update(reviewed_by=self.env.uid, reviewed_at=fields.Datetime.now())
                super(Detail, rec).write(values)
            return True
        if set(vals) & {'recorded_by', 'recorded_at', 'quantity', 'total_pieces', 'area_sqm', 'area_sqft', 'packaging_snapshot', 'reviewed_by', 'reviewed_at'}:
            raise AccessError(_('Calculated values and provenance are protected.'))
        self._editing()
        for rec in self:
            values = dict(vals)
            values.update(self._normalized(values, rec))
            super(Observation, rec).write(values)
        return True

    def action_confirm_recount(self):
        for rec in self:
            values = {key: rec[key].id if rec._fields[key].type == 'many2one' else rec[key] for key in (
                'inspector_boxes', 'inspector_loose', 'inspector_shade', 'inspector_calibre', 'inspector_batch', 'inspector_product_id', 'inspector_lot_id')}
            rec.write(dict(values, confirm_recount=True))
        return True


class Pallet(models.Model):
    _name = 'gt.ceramic.dispatch.pallet'
    _inherit = 'gt.ceramic.dispatch.detail'
    _description = 'Identified Physical Inspection Pallet'
    _rec_name = 'identifier'
    identifier = fields.Char(required=True, index=True)
    package_id = fields.Many2one('stock.package', ondelete='restrict', check_company=True, index=True)
    package_role = fields.Selection([('source', 'Source Package'), ('destination', 'Destination Package')], default='destination', required=True)
    barcode = fields.Char()
    sequence = fields.Integer(default=10)
    pallet_type = fields.Char()
    notes = fields.Text()
    active_claim = fields.Boolean(readonly=True, default=True, index=True)
    observation_ids = fields.One2many('gt.ceramic.dispatch.observation', 'pallet_id')
    contents = fields.Json(compute='_compute_contents')
    expected_boxes = fields.Integer(compute='_compute_contents')
    observed_boxes = fields.Integer(compute='_compute_contents')
    observed_loose = fields.Integer(compute='_compute_contents')
    observed_pieces = fields.Integer(compute='_compute_contents')
    observed_area_sqm = fields.Float(compute='_compute_contents')
    content_line_count = fields.Integer(compute='_compute_contents')
    product_count = fields.Integer(compute='_compute_contents')
    lot_count = fields.Integer(compute='_compute_contents')
    shade_count = fields.Integer(compute='_compute_contents')
    calibre_count = fields.Integer(compute='_compute_contents')
    inspection_status = fields.Selection([('pending', 'Pending'), ('reviewed', 'Reviewed')], compute='_compute_contents')
    _identifier_unique = models.Constraint('UNIQUE(dispatch_id, identifier)', 'Duplicate physical pallet identifier in this revision.')
    _package_unique = models.Constraint('UNIQUE(dispatch_id, package_id)', 'Duplicate standard package in this revision.')

    def init(self):
        self.env.cr.execute('CREATE UNIQUE INDEX IF NOT EXISTS gt_pallet_active_identifier ON gt_ceramic_dispatch_pallet (company_id, identifier) WHERE active_claim')
        self.env.cr.execute('CREATE UNIQUE INDEX IF NOT EXISTS gt_pallet_active_package ON gt_ceramic_dispatch_pallet (company_id, package_id) WHERE active_claim AND package_id IS NOT NULL')

    def _refresh_claims(self):
        for rec in self:
            active = rec.dispatch_id.is_current and rec.dispatch_id.state not in ('cancelled', 'superseded') and rec.dispatch_id.picking_id.state not in ('done', 'cancel')
            super(Detail, rec).write({'active_claim': active})

    @api.model_create_multi
    def create(self, vals_list):
        cleaned = []
        for vals in vals_list:
            if set(vals) & {'active_claim', 'contents', 'inspection_status', 'expected_boxes', 'observed_boxes', 'observed_loose',
                            'observed_pieces', 'observed_area_sqm', 'content_line_count', 'product_count', 'lot_count', 'shade_count', 'calibre_count'}:
                raise AccessError(_('Pallet claims are controlled internally.'))
            vals = dict(vals)
            vals['identifier'] = (vals.get('identifier') or '').strip().upper()
            vals['active_claim'] = True
            if not vals['identifier']:
                raise ValidationError(_('A real physical pallet identifier is required.'))
            cleaned.append(vals)
        self._check_duplicate_values(cleaned)
        return super().create(cleaned)

    def _check_duplicate_values(self, vals_list, excluded=()):
        dispatches = self.env['gt.ceramic.dispatch'].browse([v['dispatch_id'] for v in vals_list])
        dispatches._lock()
        # Query once for a batch. Never expose the conflicting picking/customer.
        existing = self.sudo().search([('company_id', 'in', dispatches.company_id.ids), ('id', 'not in', list(excluded)),
            '|', ('identifier', 'in', [v['identifier'] for v in vals_list]),
            ('package_id', 'in', [v.get('package_id') for v in vals_list if v.get('package_id')])])
        claims = [(p.dispatch_id.id, p.company_id.id, p.identifier, p.package_id.id, p.active_claim) for p in existing]
        companies = {d.id: d.company_id.id for d in dispatches}
        for vals in vals_list:
            dispatch_id, identifier, package = vals['dispatch_id'], vals['identifier'], vals.get('package_id')
            company = companies[dispatch_id]
            for did, cid, ident, pkg, active in claims:
                if (did == dispatch_id or (cid == company and active)) and (identifier == ident or (package and package == pkg)):
                    code = 'DUPLICATE_PALLET' if identifier == ident else 'DUPLICATE_PACKAGE'
                    raise ValidationError(_('%s: duplicate identity or conflicting current physical pallet claim.', code))
            claims.append((dispatch_id, company, identifier, package, True))

    def write(self, vals):
        if set(vals) & {'active_claim', 'contents', 'inspection_status', 'expected_boxes', 'observed_boxes', 'observed_loose',
                        'observed_pieces', 'observed_area_sqm', 'content_line_count', 'product_count', 'lot_count', 'shade_count', 'calibre_count'}:
            raise AccessError(_('Pallet claims are controlled internally.'))
        vals = dict(vals)
        if 'identifier' in vals:
            vals['identifier'] = (vals['identifier'] or '').strip().upper()
            if not vals['identifier']:
                raise ValidationError(_('Physical pallet identifier is required.'))
        self._editing()
        self._check_duplicate_values([{'dispatch_id': p.dispatch_id.id, 'identifier': vals.get('identifier', p.identifier),
                                      'package_id': vals.get('package_id', p.package_id.id)} for p in self], excluded=self.ids)
        return super().write(vals)

    @api.constrains('package_id', 'dispatch_id', 'package_role')
    def _check_package(self):
        for rec in self.filtered('package_id'):
            package = rec.package_id
            package.check_access('read')
            if package.company_id and package.company_id != rec.company_id:
                raise ValidationError(_('Package belongs to another company.'))
            if package.parent_package_id or package.child_package_ids or package.package_dest_id or package.child_package_dest_ids:
                raise ValidationError(_('Nested or destination-container package layouts are unsupported.'))
            key = 'package_id' if rec.package_role == 'source' else 'result_package_id'
            operations = rec.dispatch_id.picking_id.move_line_ids.filtered(lambda ml: ml[key] == package and ml.picked and ml.quantity > 0)
            if not operations:
                raise ValidationError(_('Package is not associated with prepared outbound operations in this delivery and role.'))

    def _compute_contents(self):
        for rec in self:
            obs = rec.observation_ids
            rec.contents = {'boxes': sum(obs.mapped('boxes')), 'loose': sum(obs.mapped('loose')),
                'pieces': sum(obs.mapped('total_pieces')), 'area_sqm': sum(obs.mapped('area_sqm')),
                'line_count': len(obs), 'products': len(obs.product_id), 'lots': len(obs.lot_id),
                'shades': len(set(obs.mapped('shade'))), 'calibres': len(set(obs.mapped('calibre')))}
            rec.inspection_status = 'reviewed' if obs and len(obs.filtered('reviewed_by')) == len(obs) else 'pending'
            for field, key in [('observed_boxes', 'boxes'), ('observed_loose', 'loose'), ('observed_pieces', 'pieces'),
                               ('observed_area_sqm', 'area_sqm'), ('content_line_count', 'line_count'),
                               ('product_count', 'products'), ('lot_count', 'lots'), ('shade_count', 'shades'), ('calibre_count', 'calibres')]:
                rec[field] = rec.contents[key]
            rec.expected_boxes = 0
            if rec.package_id:
                key = 'package_id' if rec.package_role == 'source' else 'result_package_id'
                operations = rec.dispatch_id.line_ids.move_line_ids.filtered(lambda ml: ml[key] == rec.package_id)
                # Expected package boxes use confirmed per-requirement mapping.
                for line in rec.dispatch_id.line_ids:
                    selected = operations & line.move_line_ids
                    qty = sum(ml.uom_id._compute_quantity(ml.quantity, ml.product_id.uom_id, round=False) for ml in selected)
                    if qty:
                        rec.expected_boxes += line.requirement_id.packaging(qty)['full_boxes']


class Checklist(models.Model):
    _name = 'gt.ceramic.dispatch.checklist.line'
    _inherit = 'gt.ceramic.dispatch.detail'
    _description = 'Independent Loading Checklist'
    code = fields.Char(required=True)
    name = fields.Char(required=True)
    mandatory = fields.Boolean(default=True)
    critical = fields.Boolean(default=True)
    na_allowed = fields.Boolean()
    result = fields.Selection([('pending', 'Pending'), ('pass', 'Pass'), ('fail', 'Fail'), ('na', 'Not Applicable')], default='pending', required=True)
    reason = fields.Text()
    checked_by = fields.Many2one('res.users', readonly=True)
    checked_at = fields.Datetime(readonly=True)
    evidence_id = fields.Many2one('ir.attachment', ondelete='restrict')
    _code_unique = models.Constraint('UNIQUE(dispatch_id, code)', 'Checklist item already exists.')

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Mandatory checklist is generated by preparation.'))

    def _create_checklist(self, vals_list):
        return super(Detail, self).create([dict(v, result='pending', checked_by=False, checked_at=False,
                                              company_id=self.env['gt.ceramic.dispatch'].browse(v['dispatch_id']).company_id.id) for v in vals_list])

    def write(self, vals):
        if set(vals) - {'result', 'reason', 'evidence_id'}:
            raise AccessError(_('Checklist definitions and provenance are protected.'))
        for rec in self:
            rec.dispatch_id._lock()
            rec.dispatch_id._inspector()
            if rec.dispatch_id.state != 'awaiting_inspection' or rec.result != 'pending':
                raise AccessError(_('Only pending checklist items in a submitted inspection can be completed.'))
            if vals.get('evidence_id'):
                evidence = self.env['ir.attachment'].browse(vals['evidence_id'])
                evidence.check_access('read')
                if evidence.res_model != 'gt.ceramic.dispatch' or evidence.res_id != rec.dispatch_id.id or evidence.public or evidence.access_token:
                    raise AccessError(_('Checklist evidence must be private and belong to this dispatch.'))
            result = vals.get('result', rec.result)
            if result == 'na' and (not rec.na_allowed or not (vals.get('reason', rec.reason) or '').strip()):
                raise ValidationError(_('Not applicable requires an allowed item and an explanation.'))
            if result == 'na' and ((rec.code == 'loose' and any(rec.dispatch_id.observation_ids.mapped('loose')))
                    or (rec.code in ('pallets', 'contents') and (rec.dispatch_id.pallet_ids or rec.dispatch_id.require_pallets))):
                raise ValidationError(_('This checklist item is relevant to the recorded shipment and cannot be Not applicable.'))
            if result == 'fail' and not (vals.get('reason', rec.reason) or '').strip():
                raise ValidationError(_('A failed inspection item requires an explanation.'))
        return super(Detail, self).write(dict(vals, checked_by=self.env.uid, checked_at=fields.Datetime.now()))

    def unlink(self):
        raise AccessError(_('The mandatory loading checklist must be preserved.'))
