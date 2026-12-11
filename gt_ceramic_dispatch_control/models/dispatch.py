# Copyright 2026 Golok Technology. License OPL-1.
import hashlib
import json
from collections import defaultdict

from odoo import _, api, fields, models, Command
from odoo.exceptions import AccessError, ValidationError
from .readiness_cache import ReadinessCache


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False, default=str)


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def lock_companies(env, company_ids):
    # Updating the lock anchor without changing its value is deliberate: unlike
    # SELECT FOR UPDATE alone, it forces a waiting repeatable-read transaction
    # with an earlier snapshot to retry instead of missing newly inserted claims.
    for company_id in sorted(set(company_ids)):
        env.cr.execute('UPDATE res_company SET write_date = write_date WHERE id = %s', [company_id])


CHECKS = [('product', 'Correct product and tile design'), ('size', 'Correct tile size'),
          ('shade', 'Manufacturer shade checked'), ('calibre', 'Manufacturer calibre checked'),
          ('batch', 'Production batch checked'), ('boxes', 'Box count checked'),
          ('loose', 'Loose pieces checked'), ('pallets', 'Physical pallet identifiers checked'),
          ('contents', 'Pallet contents checked'), ('damage', 'Visible carton damage checked'),
          ('quantities', 'Prepared quantities reconciled'), ('differences', 'Unresolved differences reviewed')]


class Dispatch(models.Model):
    _name = 'gt.ceramic.dispatch'
    _description = 'Ceramic Physical Dispatch Verification'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _check_company_auto = True
    _order = 'id desc'

    name = fields.Char(required=True, readonly=True, copy=False)
    company_id = fields.Many2one('res.company', required=True, index=True, readonly=True)
    picking_id = fields.Many2one('stock.picking', required=True, index=True, readonly=True, check_company=True, ondelete='restrict')
    partner_id = fields.Many2one('res.partner', readonly=True)
    shipping_id = fields.Many2one('res.partner', readonly=True)
    warehouse_id = fields.Many2one('stock.warehouse', readonly=True, check_company=True)
    location_id = fields.Many2one('stock.location', readonly=True, check_company=True)
    sale_ids = fields.Many2many('sale.order', readonly=True, check_company=True)
    requirement_ids = fields.Many2many('gt.ceramic.requirement', compute='_compute_requirements', compute_sudo=False)
    revision = fields.Integer(required=True, readonly=True)
    previous_id = fields.Many2one('gt.ceramic.dispatch', readonly=True, ondelete='restrict', check_company=True)
    is_current = fields.Boolean(default=True, readonly=True, index=True, copy=False)
    operator_id = fields.Many2one('res.users', required=True, readonly=True)
    inspector_id = fields.Many2one('res.users', string='Assigned Inspector')
    submitted_by = fields.Many2one('res.users', readonly=True)
    prepared_at = fields.Datetime(readonly=True)
    submitted_at = fields.Datetime(readonly=True)
    verified_at = fields.Datetime(readonly=True)
    verified_by = fields.Many2one('res.users', readonly=True)
    state = fields.Selection([(s, s.replace('_', ' ').title()) for s in (
        'draft', 'preparing', 'awaiting_inspection', 'verified', 'discrepancy_found', 'stale', 'superseded', 'cancelled')],
        required=True, default='draft', readonly=True, index=True, copy=False)
    planned_fingerprint = fields.Char(readonly=True)
    physical_fingerprint = fields.Char(readonly=True)
    freshness_status = fields.Selection([('current', 'Current'), ('stale', 'Stale — Re-verification Required'),
                                         ('historical', 'Historical Revision')], compute='_compute_freshness', compute_sudo=False)
    notes = fields.Text()
    reason = fields.Text(string='Cancellation / Correction Reason')
    require_pallets = fields.Boolean(string='All Stock Must Be Palletized')
    line_ids = fields.One2many('gt.ceramic.dispatch.line', 'dispatch_id', readonly=True, copy=False)
    observation_ids = fields.One2many('gt.ceramic.dispatch.observation', 'dispatch_id', copy=False)
    pallet_ids = fields.One2many('gt.ceramic.dispatch.pallet', 'dispatch_id', copy=False)
    checklist_ids = fields.One2many('gt.ceramic.dispatch.checklist.line', 'dispatch_id', copy=False)
    snapshot_ids = fields.One2many('gt.ceramic.verification.snapshot', 'dispatch_id', readonly=True, copy=False)
    transition_history = fields.Json(readonly=True, copy=False)
    results = fields.Json(readonly=True, copy=False)
    totals = fields.Json(compute='_compute_totals')
    actual_pallet_count = fields.Integer(compute='_compute_totals')
    _revision_unique = models.Constraint('UNIQUE(picking_id, revision)', 'Dispatch revision already exists.')

    def init(self):
        self.env.cr.execute('CREATE UNIQUE INDEX IF NOT EXISTS gt_dispatch_current_unique ON gt_ceramic_dispatch (picking_id) WHERE is_current')

    def _authorize(self, role=None):
        self.check_access('read')
        for rec in self:
            if rec.company_id not in self.env.companies:
                raise AccessError(_('Dispatch company is not allowed.'))
            rec.picking_id.check_access('read')
        if role and not self.env.user.has_group('gt_ceramic_dispatch_control.group_' + role):
            raise AccessError(_('This operation requires the %s role.', role))

    def _lock(self):
        """Company -> picking -> dispatch. All inspection mutations use this order.

        Company serialization also protects absent pallet-claim rows. PostgreSQL
        repeatable-read conflicts are retried by Odoo's normal transaction layer.
        """
        self._authorize()
        self.env.flush_all()
        lock_companies(self.env, self.company_id.ids)
        for table, ids in [('stock_picking', self.picking_id.ids),
                           ('gt_ceramic_dispatch', self.ids)]:
            if ids:
                self.env.cr.execute('SELECT id FROM ' + table + ' WHERE id IN %s ORDER BY id FOR UPDATE', [tuple(sorted(ids))])
        self.invalidate_recordset()

    def _set(self, values):
        return super(Dispatch, self).write(values)

    def _transition(self, state, reason=''):
        self.ensure_one()
        history = list(self.transition_history or [])
        history.append({'from': self.state, 'to': state, 'actor': self.env.uid,
                        'at': str(fields.Datetime.now()), 'reason': reason})
        self._set({'state': state, 'transition_history': history})
        self.pallet_ids._refresh_claims()

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Use Prepare Verification on a Delivery Order.'))

    def write(self, vals):
        self._lock()
        allowed = {'notes', 'reason', 'inspector_id', 'require_pallets', 'observation_ids', 'pallet_ids', 'checklist_ids'}
        if set(vals) - allowed:
            raise AccessError(_('Protected dispatch values can only change through controlled actions.'))
        for rec in self:
            if set(vals) <= {'inspector_id', 'reason'} and self.env.user.has_group('gt_ceramic_dispatch_control.group_dispatch_manager'):
                rec._authorize('dispatch_manager')
                if 'inspector_id' in vals and rec.state not in ('draft', 'preparing'):
                    raise AccessError(_('Create a correction revision to reassign submitted inspection.'))
            elif rec.state in ('draft', 'preparing') and rec.is_current:
                rec._authorize('warehouse_operator')
            elif set(vals) <= {'checklist_ids', 'observation_ids'} and rec.state == 'awaiting_inspection':
                rec._inspector()
            else:
                raise AccessError(_('Submitted inspection evidence is protected. Create a correction revision.'))
            if 'inspector_id' in vals:
                user = self.env['res.users'].browse(vals['inspector_id'])
                if not user or not user.active or rec.company_id not in user.company_ids or not user.has_group('gt_ceramic_dispatch_control.group_dispatch_inspector'):
                    raise ValidationError(_('Assign an active inspector authorized for this company.'))
        return super().write(vals)

    def unlink(self):
        raise AccessError(_('Dispatch verification history must be preserved.'))

    def _inspector(self):
        self.ensure_one()
        self._authorize('dispatch_inspector')
        if self.env.uid in ({self.operator_id.id, self.submitted_by.id} | set(self.observation_ids.recorded_by.ids)):
            raise AccessError(_('Independent inspection cannot be performed by the preparing/submitting operator.'))
        if self.inspector_id != self.env.user:
            raise AccessError(_('Only the assigned inspector can record this inspection.'))

    def action_start(self):
        self._lock()
        for rec in self:
            rec._authorize('warehouse_operator')
            if rec.state != 'draft' or not rec.is_current:
                raise ValidationError(_('Only a current draft can start preparation.'))
            rec._transition('preparing', 'Physical preparation started')
        return True

    def action_submit(self):
        self.ensure_one()
        self._lock()
        self._authorize('warehouse_operator')
        if self.state != 'preparing' or not self.is_current or not self.observation_ids or not self.inspector_id:
            raise ValidationError(_('Submit a current preparation with observations and an assigned inspector.'))
        if self.inspector_id.id in ({self.env.uid, self.operator_id.id} | set(self.observation_ids.recorded_by.ids)):
            raise ValidationError(_('Assign an independent inspector.'))
        if not self.check_freshness():
            return False
        self._set({'submitted_by': self.env.uid, 'submitted_at': fields.Datetime.now(),
                   'physical_fingerprint': fingerprint(self._physical_data())})
        self._transition('awaiting_inspection', 'Operator observations submitted')
        return True

    def action_inspect(self):
        self.ensure_one()
        self._lock()
        self._inspector()
        if self.state != 'awaiting_inspection' or not self.is_current:
            raise ValidationError(_('Inspection requires a current submitted preparation.'))
        if not self.check_freshness():
            return False
        results = self.env['gt.ceramic.reconciliation']._reconcile(self)
        self._set({'results': results})
        if any(r.get('severity', 'error') == 'error' for r in results):
            self._transition('discrepancy_found', 'Independent inspection found unresolved discrepancies')
            return False
        self._transition('awaiting_inspection', 'Independent reconciliation passed; physical verification completion pending')
        return True

    def action_verify(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            if not self.action_inspect():
                return False
            now = fields.Datetime.now()
            data = self._snapshot_data()
            data.update({'verified_at': str(now), 'verified_by': self.env.uid})
            snapshot = self.env['gt.ceramic.verification.snapshot']
            snapshot._create_snapshot(self, data)
            self._set({'verified_at': now, 'verified_by': self.env.uid,
                       'physical_fingerprint': fingerprint(self._physical_data())})
            self._transition('verified', 'Independent physical inspection passed; delivery remains standard')
        return True

    def action_replace(self):
        self.ensure_one()
        self._lock()
        self._authorize('dispatch_manager')
        if not self.is_current or self.state not in ('stale', 'discrepancy_found', 'verified') or not (self.reason or '').strip():
            raise ValidationError(_('Supply a correction reason on a current stale, discrepant or verified revision.'))
        with self.env.cr.savepoint():
            self._set({'is_current': False})
            self._transition('superseded', self.reason)
            new = self.picking_id._ceramic_prepare(previous=self)
        return {'type': 'ir.actions.act_window', 'res_model': self._name, 'view_mode': 'form', 'res_id': new.id}

    def action_reopen(self):
        return self.action_replace()

    def action_cancel(self):
        self._lock()
        for rec in self:
            rec._authorize('dispatch_manager')
            if not rec.is_current or rec.state in ('cancelled', 'superseded') or not (rec.reason or '').strip():
                raise ValidationError(_('A current verification and cancellation reason are required.'))
            rec._set({'is_current': False})
            rec._transition('cancelled', rec.reason)
        return True

    def check_freshness(self):
        self.ensure_one()
        self._lock()
        if self.state in ('cancelled', 'superseded') or not self.is_current:
            return False
        fresh = self._current_freshness()
        if not fresh and self.state != 'stale':
            self._transition('stale', 'Material delivery or inspection data changed')
        return bool(fresh and self.state != 'stale')

    def _current_freshness(self):
        self.ensure_one()
        fresh = self.planned_fingerprint == fingerprint(self.picking_id._ceramic_plan_data())
        if self.state == 'verified':
            fresh &= self.physical_fingerprint == fingerprint(self._physical_data())
        return bool(fresh and self.state != 'stale')

    def _compute_freshness(self):
        # Read-only UI contract: no documents, snapshots or transitions are
        # created while loading a view. Authoritative actions recheck under lock.
        for rec in self:
            rec.freshness_status = ('historical' if not rec.is_current or rec.state in ('cancelled', 'superseded')
                                    else ('current' if rec._current_freshness() else 'stale'))

    def action_refresh(self):
        for rec in self:
            rec.check_freshness()
        return True

    def _physical_data(self):
        self.ensure_one()
        cache = self.env.context.get('_gt_ceramic_batch')
        attachments = (cache.attachments.filtered(lambda a: a.res_id == self.id) if isinstance(cache, ReadinessCache)
            else self.env['ir.attachment'].search([('res_model', '=', self._name), ('res_id', '=', self.id)]))
        return {'evidence': attachments.sorted('id').read(['name', 'checksum', 'file_size', 'mimetype', 'company_id'], load=None),
            'observations': self.observation_ids.sorted('id').read([
            'product_id', 'lot_id', 'raw_product', 'raw_lot', 'shade', 'calibre', 'batch', 'pallet_id',
            'line_id', 'boxes', 'loose', 'quantity', 'total_pieces', 'area_sqm', 'area_sqft', 'packaging_snapshot', 'notes', 'recorded_by', 'recorded_at',
            'inspector_boxes', 'inspector_loose', 'inspector_shade', 'inspector_calibre', 'inspector_batch',
            'reviewed_by', 'reviewed_at', 'inspection_notes', 'evidence_id', 'inspector_product_id', 'inspector_lot_id'], load=None),
            'pallets': [dict(p.read(['identifier', 'package_id', 'package_role', 'barcode', 'sequence', 'notes'], load=None)[0],
                             package_name=p.package_id.name or False,
                             contents=[{'observation_id': o.id, 'product_id': o.product_id.id, 'lot_id': o.lot_id.id,
                                        'boxes': o.boxes, 'loose': o.loose, 'pieces': o.total_pieces,
                                        'area_sqm': o.area_sqm} for o in p.observation_ids.sorted('id')])
                        for p in self.pallet_ids.sorted('id')],
            'checklist': self.checklist_ids.sorted('id').read(['code', 'name', 'result', 'reason', 'checked_by', 'checked_at', 'evidence_id'], load=None),
            'require_pallets': self.require_pallets}

    def _snapshot_data(self):
        self.ensure_one()
        return {'schema': 1, 'dispatch': self.name, 'revision': self.revision, 'company': self.company_id.name,
                'company_id': self.company_id.id, 'picking': self.picking_id.name, 'picking_id': self.picking_id.id,
                'customer': self.partner_id.display_name, 'shipping': self.shipping_id.contact_address,
                'requirements': self.line_ids.requirement_id.read(['revision', 'snapshot', 'ceramic_policy', 'ceramic_loose_allowed']),
                'plan': self.line_ids.sorted('id').read(['move_id', 'move_line_ids', 'requirement_id', 'product_id', 'lot_id',
                    'shade', 'calibre', 'batch', 'quantity', 'boxes', 'loose', 'area_sqm', 'area_sqft', 'estimated_pallets', 'packaging_snapshot']),
                'physical': self._physical_data(), 'totals': self.totals, 'results': self.results,
                'operator': self.operator_id.display_name, 'operator_id': self.operator_id.id,
                'verification_notes': self.notes,
                'inspector': self.inspector_id.display_name, 'submitted_by': self.submitted_by.id,
                'prepared_at': str(self.prepared_at), 'submitted_at': str(self.submitted_at),
                'planned_fingerprint': self.planned_fingerprint}

    def _compute_requirements(self):
        for rec in self:
            rec.requirement_ids = rec.line_ids.requirement_id

    def _compute_totals(self):
        for rec in self:
            obs = rec.observation_ids
            estimates = defaultdict(int)
            for line in rec.line_ids:
                data = json.loads(line.packaging_snapshot)
                estimates[(line.product_id.id, data['boxes_per_pallet'])] += line.boxes
            rec.actual_pallet_count = len(rec.pallet_ids)
            rec.totals = {'boxes': sum(obs.mapped('boxes')), 'loose': sum(obs.mapped('loose')),
                          'pieces': sum(obs.mapped('total_pieces')), 'area_sqm': sum(obs.mapped('area_sqm')),
                          'area_sqft': sum(obs.mapped('area_sqft')), 'actual_pallets': len(rec.pallet_ids),
                          'palletized_boxes': sum(obs.filtered('pallet_id').mapped('boxes')),
                          'unpalletized_boxes': sum(obs.filtered(lambda o: not o.pallet_id).mapped('boxes')),
                          'estimated_pallets': sum((boxes + capacity - 1) // capacity for (_, capacity), boxes in estimates.items())}

    def lookup_identifier(self, kind, value):
        self.ensure_one()
        self._authorize()
        value = (value or '').strip()
        if kind not in ('product', 'lot', 'package', 'pallet') or not value:
            raise ValidationError(_('Enter an identifier and supported lookup type.'))
        model, domain = {
            'product': ('product.product', [('barcode', '=', value), '|', ('company_id', '=', False), ('company_id', '=', self.company_id.id)]),
            'lot': ('stock.lot', [('name', '=', value), ('company_id', '=', self.company_id.id)]),
            'package': ('stock.package', [('name', '=', value), '|', ('company_id', '=', False), ('company_id', '=', self.company_id.id)]),
            'pallet': ('gt.ceramic.dispatch.pallet', [('identifier', '=', value.upper()), ('dispatch_id', '=', self.id)]),
        }[kind]
        records = self.env[model].search(domain, limit=101)
        return {'status': 'unknown' if not records else ('ambiguous' if len(records) > 1 else 'match'),
                'raw': value, 'model': model, 'ids': records.ids, 'requires_selection': len(records) > 1}


class Snapshot(models.Model):
    _name = 'gt.ceramic.verification.snapshot'
    _description = 'Immutable Physical Verification Snapshot'
    dispatch_id = fields.Many2one('gt.ceramic.dispatch', required=True, ondelete='restrict', index=True)
    company_id = fields.Many2one(related='dispatch_id.company_id', store=True, index=True)
    payload = fields.Json(required=True)
    fingerprint = fields.Char(required=True)
    _dispatch_unique = models.Constraint('UNIQUE(dispatch_id)', 'Only one finalized snapshot per revision is permitted.')

    def _create_snapshot(self, dispatch, data):
        dispatch._inspector()
        return super().create({'dispatch_id': dispatch.id, 'payload': json.loads(canonical(data)), 'fingerprint': fingerprint(data)})

    @api.model_create_multi
    def create(self, vals_list):
        raise AccessError(_('Snapshots are created only by independent verification.'))

    def write(self, vals):
        raise AccessError(_('Verification snapshots are immutable.'))

    def unlink(self):
        raise AccessError(_('Verification snapshots must be preserved.'))
