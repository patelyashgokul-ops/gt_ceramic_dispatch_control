# Copyright 2026 Golok Technology. License OPL-1.
from collections import defaultdict
from odoo import _, api, fields, models, Command
from odoo.exceptions import AccessError, ValidationError
from .dispatch import CHECKS, Dispatch, fingerprint, lock_companies
from .readiness_cache import ReadinessCache


class Picking(models.Model):
    _inherit = 'stock.picking'
    ceramic_dispatch_ids = fields.One2many('gt.ceramic.dispatch', 'picking_id', copy=False)

    def _ceramic_scope(self):
        self.ensure_one()
        self.check_access('read')
        if self.company_id not in self.env.companies:
            raise AccessError(_('Delivery company is not allowed.'))
        if (self.state in ('done', 'cancel', 'draft') or self.picking_type_id.code != 'outgoing'
                or self.location_dest_id.usage != 'customer' or self.location_id.usage == 'customer'
                or self.move_ids.origin_returned_move_id):
            raise ValidationError(_('Prepare verification only for an open confirmed outbound customer delivery.'))
        if self.owner_id:
            raise ValidationError(_('Owner-restricted dispatch inspection is unsupported.'))
        cache = self.env.context.get('_gt_ceramic_batch')
        profiles = (cache.profiles.filtered(lambda p: p.company_id == self.company_id and p.product_id in self.move_ids.product_id)
            if isinstance(cache, ReadinessCache) else self.env['gt.ceramic.profile'].with_context(active_test=False).search([
            ('company_id', '=', self.company_id.id), ('product_id', 'in', self.move_ids.product_id.ids)]))
        moves = self.move_ids.filtered(lambda m: m.product_id in profiles.product_id and m.state not in ('done', 'cancel'))
        if not moves:
            raise ValidationError(_('This delivery has no ceramic-controlled products.'))
        moves.check_access('read')
        for move in moves:
            req = move.ceramic_requirement_id
            if not req or req.company_id != self.company_id or req.product_id != move.product_id or not move.sale_line_id or req != move.sale_line_id.ceramic_requirement_id:
                raise ValidationError(_('A consistent confirmed ceramic requirement revision is required for every ceramic move.'))
            req.check_access('read')
            if move.restrict_partner_id or move.uom_id != move.product_id.uom_id:
                raise ValidationError(_('Owner-specific or alternate stock UoM configurations are unsupported.'))
        return moves

    def _ceramic_plan_data(self):
        """Material stock input only, stable ordering and unrounded conversion.

        Include unpicked lines as material input without treating reservations
        as preparation. This catches later additions/removals and pick changes.
        """
        self.ensure_one()
        self.check_access('read')
        cache = self.env.context.get('_gt_ceramic_batch')
        profiles = (cache.profiles.filtered(lambda p: p.company_id == self.company_id and p.product_id in self.move_ids.product_id)
            if isinstance(cache, ReadinessCache) else self.env['gt.ceramic.profile'].with_context(active_test=False).search([
            ('company_id', '=', self.company_id.id), ('product_id', 'in', self.move_ids.product_id.ids)]))
        moves = self.move_ids.filtered(lambda m: m.ceramic_requirement_id or m.product_id in profiles.product_id).sorted('id')
        metadata = (cache.metadata.filtered(lambda m: m.company_id == self.company_id and m.lot_id in moves.move_line_ids.lot_id)
            if isinstance(cache, ReadinessCache) else self.env['gt.ceramic.lot.profile'].with_context(active_test=False).search([
            ('company_id', '=', self.company_id.id), ('lot_id', 'in', moves.move_line_ids.lot_id.ids)]))
        packages = moves.move_line_ids.package_id | moves.move_line_ids.result_package_id
        return {'company': self.company_id.id, 'destination': self.location_dest_id.id,
                'source': self.location_id.id, 'state': self.state, 'partner': self.partner_id.id,
                'moves': [{'id': m.id, 'product': m.product_id.id, 'uom': m.uom_id.id,
                    'requirement': m.ceramic_requirement_id.id, 'snapshot': m.ceramic_requirement_id.snapshot,
                    'state': m.state, 'lines': [{'id': ml.id, 'product': ml.product_id.id, 'lot': ml.lot_id.id,
                        'quantity': ml.uom_id._compute_quantity(ml.quantity, ml.product_id.uom_id, round=False),
                        'uom': ml.uom_id.id, 'picked': ml.picked, 'source_package': ml.package_id.id,
                        'destination_package': ml.result_package_id.id, 'source': ml.location_id.id,
                        'destination': ml.location_dest_id.id, 'owner': ml.owner_id.id}
                        for ml in m.move_line_ids.sorted('id')]} for m in moves],
                'metadata': [{'lot': r.lot_id.id, 'shade': r.shade_id.code, 'calibre': r.calibre_id.code,
                              'batch': r.production_batch, 'active': r.active,
                              'shade_active': r.shade_id.active, 'calibre_active': r.calibre_id.active} for r in metadata.sorted('id')],
                'packages': [{'id': p.id, 'identifier': p.name, 'company': p.company_id.id,
                    'parent': p.parent_package_id.id, 'children': sorted(p.child_package_ids.ids),
                    'destination_container': p.package_dest_id.id, 'destination_children': sorted(p.child_package_dest_ids.ids)}
                    for p in packages.sorted('id')]}

    def _ceramic_prepare(self, previous=None):
        self.ensure_one()
        self.check_access('read')
        role = 'dispatch_manager' if previous else 'warehouse_operator'
        if not self.env.user.has_group('gt_ceramic_dispatch_control.group_' + role):
            raise AccessError(_('Dispatch preparation requires the %s role.', role))
        if self.company_id not in self.env.companies:
            raise AccessError(_('Delivery company is not allowed.'))
        self.env.flush_all()
        lock_companies(self.env, self.company_id.ids)
        self.env.cr.execute('SELECT id FROM stock_picking WHERE id=%s FOR UPDATE', [self.id])
        self.invalidate_recordset()
        current = self.env['gt.ceramic.dispatch'].search([('picking_id', '=', self.id), ('is_current', '=', True)])
        if current:
            current._authorize()
            return current
        moves = self._ceramic_scope()
        operations = moves.move_line_ids.filtered(lambda ml: ml.picked and ml.quantity > 0)
        operations.check_access('read')
        if not operations:
            raise ValidationError(_('Explicitly picked prepared ceramic execution lines are required; reservations alone are insufficient.'))
        if any(ml.owner_id or ml.uom_id != ml.product_id.uom_id or ml.company_id != self.company_id or not ml.lot_id for ml in operations):
            raise ValidationError(_('Prepared ceramic operations require a lot, company-owned stock and the configured base UoM.'))
        sequence = self.env['ir.sequence'].sudo().search([('code', '=', 'gt.ceramic.dispatch'), ('company_id', '=', self.company_id.id)], limit=1)
        if not sequence:
            sequence = self.env['ir.sequence'].sudo().create({'name': 'Ceramic Dispatch ' + self.company_id.name,
                'code': 'gt.ceramic.dispatch', 'company_id': self.company_id.id,
                'prefix': 'CD/%s/' % self.company_id.id, 'padding': 6})
        latest = self.env['gt.ceramic.dispatch'].search([('picking_id', '=', self.id)], order='revision desc', limit=1)
        doc_model = self.env['gt.ceramic.dispatch']
        doc = super(Dispatch, doc_model).create({'name': sequence._next(), 'company_id': self.company_id.id,
            'state': 'draft', 'is_current': True, 'inspector_id': False, 'submitted_by': False,
            'submitted_at': False, 'verified_at': False, 'verified_by': False, 'physical_fingerprint': False,
            'results': False, 'observation_ids': [], 'pallet_ids': [], 'checklist_ids': [], 'snapshot_ids': [],
            'picking_id': self.id, 'partner_id': self.partner_id.commercial_partner_id.id, 'shipping_id': self.partner_id.id,
            'warehouse_id': self.picking_type_id.warehouse_id.id, 'location_id': self.location_id.id,
            'sale_ids': [Command.set(moves.sale_line_id.order_id.ids)], 'revision': latest.revision + 1 if latest else 1,
            'previous_id': (previous or latest).id, 'operator_id': previous.operator_id.id if previous else self.env.uid, 'prepared_at': fields.Datetime.now(),
            'planned_fingerprint': fingerprint(self._ceramic_plan_data()),
            'transition_history': [{'from': False, 'to': 'draft', 'actor': self.env.uid, 'at': str(fields.Datetime.now()),
                                    'reason': previous.reason if previous else 'Explicit delivery preparation'}]})
        metadata = self.env['gt.ceramic.lot.profile'].with_context(active_test=False).search([
            ('company_id', '=', self.company_id.id), ('lot_id', 'in', operations.lot_id.ids)])
        by_lot = {r.lot_id.id: r for r in metadata}
        buckets = defaultdict(lambda: self.env['stock.move.line'])
        for ml in operations:
            buckets[(ml.move_id.id, ml.lot_id.id)] |= ml
        vals_list = []
        for (move_id, lot_id), lines in sorted(buckets.items()):
            move = lines.move_id
            req = move.ceramic_requirement_id
            quantity = sum(ml.uom_id._compute_quantity(ml.quantity, ml.product_id.uom_id, round=False) for ml in lines)
            packaging = req.packaging(quantity)
            if packaging['loose_pieces'] and not req.ceramic_loose_allowed:
                raise ValidationError(_('Prepared execution contains loose pieces prohibited by confirmed requirements.'))
            meta = by_lot.get(lot_id)
            vals_list.append({'dispatch_id': doc.id, 'move_id': move_id, 'move_line_ids': [Command.set(lines.ids)],
                'requirement_id': req.id, 'product_id': move.product_id.id, 'lot_id': lot_id,
                'shade': meta.shade_id.code if meta else False, 'calibre': meta.calibre_id.code if meta else False,
                'batch': meta.production_batch if meta else False, 'quantity': quantity, 'boxes': packaging['full_boxes'],
                'loose': packaging['loose_pieces'], 'area_sqm': packaging['area_sqm'], 'area_sqft': packaging['area_sqft'],
                'estimated_pallets': packaging['estimated_box_based_pallets'], 'packaging_snapshot': req.snapshot})
        self.env['gt.ceramic.dispatch.line']._create_plan(vals_list)
        self.env['gt.ceramic.dispatch.checklist.line']._create_checklist([
            {'dispatch_id': doc.id, 'code': code, 'name': name, 'na_allowed': code in ('loose', 'pallets', 'contents')}
            for code, name in CHECKS])
        return doc

    def action_ceramic_prepare(self):
        self.ensure_one()
        with self.env.cr.savepoint():
            doc = self._ceramic_prepare()
        return {'type': 'ir.actions.act_window', 'name': _('Physical Dispatch Verification'),
                'res_model': 'gt.ceramic.dispatch', 'view_mode': 'form', 'res_id': doc.id}

    def action_ceramic_dispatches(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Dispatch Verification History'),
                'res_model': 'gt.ceramic.dispatch', 'view_mode': 'list,form', 'domain': [('picking_id', '=', self.id)]}

    def action_cancel(self):
        docs = self.env['gt.ceramic.dispatch'].sudo().search([('picking_id', 'in', self.ids), ('is_current', '=', True)])
        if docs:
            docs._lock()
        result = super().action_cancel()
        for doc in docs:
            if doc.state != 'cancelled':
                doc._set({'is_current': False})
                doc._transition('cancelled', 'Standard delivery cancelled')
        return result

    def _action_done(self):
        docs = self.env['gt.ceramic.dispatch'].sudo().search([('picking_id', 'in', self.ids), ('is_current', '=', True)])
        if docs:
            docs._lock()
        result = super()._action_done()
        docs.pallet_ids._refresh_claims()
        return result

    def write(self, vals):
        # No enforcement at stock completion: Phase 4 owns the authoritative gate.
        tracked = self.env['gt.ceramic.dispatch'].sudo().search([('picking_id', 'in', self.ids), ('is_current', '=', True)]) if self.ids else self.env['gt.ceramic.dispatch']
        if tracked and set(vals) & {'state', 'location_id', 'location_dest_id', 'partner_id', 'move_ids', 'move_line_ids'}:
            self.env.flush_all()
            lock_companies(self.env, self.company_id.ids)
        result = super().write(vals)
        if tracked and vals.get('state') in ('done', 'cancel'):
            for doc in tracked:
                if vals['state'] == 'cancel':
                    doc._set({'is_current': False})
                    doc._transition('cancelled', 'Standard delivery cancelled')
                doc.pallet_ids._refresh_claims()
        return result


class MoveLine(models.Model):
    _inherit = 'stock.move.line'

    def _ceramic_lock_pickings(self, extra=()):
        ids = sorted(set(self.picking_id.ids) | set(extra))
        docs = self.env['gt.ceramic.dispatch'].sudo().search([('picking_id', 'in', ids), ('is_current', '=', True)])
        if docs:
            docs._lock()
        return docs

    @api.model_create_multi
    def create(self, vals_list):
        move_ids = [v['move_id'] for v in vals_list if v.get('move_id')]
        picking_ids = self.env['stock.move'].sudo().browse(move_ids).picking_id.ids
        self._ceramic_lock_pickings([v['picking_id'] for v in vals_list if v.get('picking_id')] + picking_ids)
        return super().create(vals_list)

    def write(self, vals):
        material = {'move_id', 'picking_id', 'quantity', 'uom_id', 'picked', 'product_id', 'lot_id', 'package_id',
                    'result_package_id', 'location_id', 'location_dest_id', 'owner_id'}
        if material & set(vals):
            self._ceramic_lock_pickings([vals['picking_id']] if vals.get('picking_id') else [])
        return super().write(vals)

    def unlink(self):
        self._ceramic_lock_pickings()
        return super().unlink()


class Move(models.Model):
    _inherit = 'stock.move'

    @api.model_create_multi
    def create(self, vals_list):
        MoveLine._ceramic_lock_pickings(self, [v['picking_id'] for v in vals_list if v.get('picking_id')])
        return super().create(vals_list)

    def write(self, vals):
        if set(vals) & {'picking_id', 'product_id', 'uom_id', 'quantity', 'picked', 'product_uom_qty',
                        'location_id', 'location_dest_id', 'ceramic_requirement_id', 'move_line_ids', 'state'}:
            MoveLine._ceramic_lock_pickings(self, [vals['picking_id']] if vals.get('picking_id') else [])
        return super().write(vals)

    def unlink(self):
        MoveLine._ceramic_lock_pickings(self)
        return super().unlink()


class Package(models.Model):
    _inherit = 'stock.package'

    def write(self, vals):
        if set(vals) & {'name', 'company_id', 'parent_package_id', 'child_package_ids', 'package_dest_id', 'child_package_dest_ids'}:
            pallets = self.env['gt.ceramic.dispatch.pallet'].sudo().search([('package_id', 'in', self.ids), ('active_claim', '=', True)])
            if pallets:
                lock_companies(self.env, pallets.company_id.ids)
        return super().write(vals)


class Attachment(models.Model):
    _inherit = 'ir.attachment'

    def _ceramic_evidence_guard(self, vals=None):
        vals = vals or {}
        for rec in self:
            if rec.res_model == 'gt.ceramic.dispatch' and rec.res_id:
                doc = self.env['gt.ceramic.dispatch'].browse(rec.res_id)
                doc._lock()
                doc._authorize('warehouse_operator')
                if doc.state not in ('draft', 'preparing') or not doc.is_current:
                    raise AccessError(_('Submitted/finalized inspection evidence cannot be changed or removed.'))
                if set(vals) & {'res_model', 'res_id', 'public', 'access_token', 'company_id'}:
                    raise AccessError(_('Inspection evidence cannot be reassigned or made public.'))

    @api.model_create_multi
    def create(self, vals_list):
        cleaned = []
        defaults = self.default_get(['res_model', 'res_id', 'company_id', 'public', 'access_token'])
        for vals in vals_list:
            vals = dict(vals)
            if vals.get('res_model', defaults.get('res_model')) == 'gt.ceramic.dispatch':
                vals = dict(defaults, **vals)
            if vals.get('res_model') == 'gt.ceramic.dispatch':
                doc = self.env['gt.ceramic.dispatch'].browse(vals.get('res_id'))
                doc.ensure_one()
                doc._lock()
                doc._authorize('warehouse_operator')
                if doc.state not in ('draft', 'preparing') or not doc.is_current or vals.get('public') or vals.get('access_token'):
                    raise AccessError(_('Evidence must be private and belong to a current preparation.'))
                if vals.get('company_id') and vals['company_id'] != doc.company_id.id:
                    raise AccessError(_('Evidence company does not match dispatch.'))
                vals['company_id'] = doc.company_id.id
            cleaned.append(vals)
        return super().create(cleaned)

    def write(self, vals):
        self._ceramic_evidence_guard(vals)
        if vals.get('res_model') == 'gt.ceramic.dispatch' or ('res_id' in vals and any(r.res_model == 'gt.ceramic.dispatch' for r in self)):
            raise AccessError(_('Create new private evidence on the dispatch instead of reassigning attachments.'))
        return super().write(vals)

    def unlink(self):
        self._ceramic_evidence_guard()
        return super().unlink()
