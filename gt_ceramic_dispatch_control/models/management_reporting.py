# Copyright 2026 Golok Technology. License OPL-1.
from collections import defaultdict
from datetime import date, datetime, timedelta
import pytz

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError
from odoo.orm.domains import Domain
from .dispatch_authorization import STATES
from .readiness_cache import ReadinessCache


class ManagementReporting(models.Model):
    _inherit = 'gt.ceramic.dispatch'

    @api.model
    def _management_scope(self, filters=None):
        filters = {} if filters is None else filters
        if not isinstance(filters, dict):
            raise ValidationError(_('Reporting filters must be a mapping.'))
        extra = {'dispatch_status', 'severity', 'concession_state', 'shipment_id', 'concession_date'}
        base = {k: v for k, v in filters.items() if k not in extra}
        verified = self._reporting_domain(base)
        for key, choices in (
            ('dispatch_status', dict(STATES)), ('severity', {'hard', 'concession', 'warning'}),
            ('concession_state', {'draft', 'submitted', 'approved', 'rejected', 'withdrawn', 'invalidated', 'consumed'}),
            ('concession_date', {'request', 'decision', 'consumption'}),
        ):
            if filters.get(key) and (not isinstance(filters[key], str) or filters[key] not in choices):
                raise ValidationError(_('Unsupported status or date basis.'))
        companies = base.get('company_ids', [self.env.company.id])
        bounds = [(d[1], d[2]) for d in verified if isinstance(d, tuple) and d[0] == 'picking_id.scheduled_date']
        header = [('company_id', 'in', companies)]
        open_domain = [('company_id', 'in', companies), ('state', 'not in', ['done', 'cancel']),
            ('picking_type_id.code', '=', 'outgoing'), ('location_dest_id.usage', '=', 'customer'),
            ('location_id.usage', '!=', 'customer')]
        profiles = self.env['gt.ceramic.profile'].with_context(active_test=False).search([('company_id', 'in', companies)])
        controlled = Domain('ceramic_requirement_id', '!=', False)
        for company in self.env['res.company'].browse(companies):
            products = profiles.filtered(lambda p: p.company_id == company).product_id.ids
            if products:
                controlled |= Domain('company_id', '=', company.id) & Domain('product_id', 'in', products)
        open_domain.append(('move_ids', 'any', list(controlled)))
        material = []
        for key, value in base.items():
            if key == 'warehouse_id' and value:
                open_domain.append(('picking_type_id.warehouse_id', '=', value))
                header.append(('warehouse_id', '=', value))
            elif key == 'customer_id' and value:
                open_domain.append(('partner_id.commercial_partner_id', '=', value))
                header.append(('partner_id', '=', value))
            elif key == 'product_id' and value:
                material.append(('product_id', '=', value))
            elif key in ('shade_id', 'calibre_id') and value:
                record = self.env['gt.ceramic.' + key[:-3]].browse(value)
                material += [(key[:-3], '=', record.code), ('company_id', '=', record.company_id.id)]
        if material:
            # Existing revisions identify the actual prepared shade/calibre;
            # unprepared work can only match explicit required master IDs.
            prepared = [('line_ids', 'any', material)]
            pending = []
            if base.get('product_id'):
                pending.append(('product_id', '=', base['product_id']))
            for dimension in ('shade', 'calibre'):
                if base.get(dimension + '_id'):
                    pending.append(('ceramic_requirement_id.ceramic_' + dimension + '_id', '=', base[dimension + '_id']))
            open_domain += ['|', ('ceramic_dispatch_ids', 'any', [('is_current', '=', True)] + prepared),
                            '&', ('ceramic_dispatch_ids', 'not any', [('is_current', '=', True)]), ('move_ids', 'any', pending)]
        for op, value in bounds:
            open_domain.append(('scheduled_date', op, value))
            header.append(('completed_at', op, value))
        operational = any(self.env.user.has_group('gt_ceramic_dispatch_control.group_' + r) for r in
                          ('warehouse_operator', 'dispatch_inspector', 'dispatch_manager', 'auditor'))
        if not operational:
            open_domain.append(('move_ids.sale_line_id.order_id', 'any', [('id', 'access', 'read')]))
        if filters.get('shipment_id'):
            identifier = filters['shipment_id']
            if type(identifier) is not int or identifier <= 0:
                raise ValidationError(_('Invalid shipment filter.'))
            shipment = self.env['gt.ceramic.shipment'].browse(identifier).exists()
            if not shipment:
                raise AccessError(_('Selected shipment is unavailable.'))
            shipment._authorize()
            if shipment.company_id.id not in companies:
                raise AccessError(_('Selected shipment belongs to another selected scope.'))
            header.append(('id', '=', shipment.id))
            open_domain.append(('id', '=', shipment.picking_id.id))
        if material:
            header.append(('line_ids', 'any', material))
        lines = [('shipment_id', 'any', header)] + material
        mismatch = [('company_id', 'in', companies)]
        concession = [('company_id', 'in', companies)]
        for key, field in (('warehouse_id', 'warehouse_id'), ('customer_id', 'partner_id'), ('product_id', 'product_id')):
            if base.get(key):
                mismatch.append((field, '=', base[key]))
                concession.append((field, '=', base[key]))
        for key in ('shade_id', 'calibre_id'):
            if base.get(key):
                master = self.env['gt.ceramic.' + key[:-3]].browse(base[key])
                mismatch += [(key[:-3], '=', master.code), ('company_id', '=', master.company_id.id)]
                concession += [('exception_id.' + key[:-3], '=', master.code), ('company_id', '=', master.company_id.id)]
        concession_timestamp = {'request': 'requested_at', 'decision': 'decided_at', 'consumption': 'consumed_at'}[filters.get('concession_date') or 'request']
        for op, value in bounds:
            mismatch.append(('detected_at', op, value))
            concession.append((concession_timestamp, op, value))
        if filters.get('severity'):
            mismatch.append(('severity', '=', filters['severity']))
        if filters.get('concession_state'):
            concession.append(('state', '=', filters['concession_state']))
        if filters.get('shipment_id'):
            shipment = self.env['gt.ceramic.shipment'].browse(filters['shipment_id'])
            mismatch.append(('picking_id', '=', shipment.picking_id.id))
            concession.append(('picking_id', '=', shipment.picking_id.id))
        return {'base': base, 'companies': companies, 'bounds': bounds, 'open': open_domain,
                'headers': header, 'lines': lines, 'material': material, 'mismatch': mismatch,
                'concession': concession, 'concession_timestamp': concession_timestamp}

    @api.model
    def get_management_filter_options(self, company_ids=None):
        scope = self._management_scope({'company_ids': company_ids} if company_ids is not None else {})
        result = self.get_inspection_filter_options(company_ids)
        profiles = self.env['gt.ceramic.profile'].with_context(active_test=False).search([('company_id', 'in', scope['companies'])])
        products = {r['id']: r for r in result['product_id']}
        for product in profiles.product_id[:200]:
            products[product.id] = {'id': product.id, 'name': product.display_name}
        result['product_id'] = list(products.values())[:200]
        for key, model, field, domain in (
            ('warehouse_id', 'gt.ceramic.shipment', 'warehouse_id', scope['headers']),
            ('customer_id', 'gt.ceramic.shipment', 'partner_id', scope['headers']),
            ('product_id', 'gt.ceramic.shipment.line', 'product_id', scope['lines']),
            ('warehouse_id', 'stock.picking', 'picking_type_id', scope['open']),
            ('customer_id', 'stock.picking', 'partner_id', scope['open']),
        ):
            choices = {r['id']: r for r in result[key]}
            for record, in self.env[model]._read_group(domain, [field], [], limit=200):
                if record:
                    if field == 'picking_type_id':
                        record = record.warehouse_id
                    elif key == 'customer_id':
                        record = record.commercial_partner_id
                    if record:
                        choices[record.id] = {'id': record.id, 'name': record.display_name}
            result[key] = list(choices.values())[:200]
        return result

    @api.model
    def search_management_filter_options(self, key, query='', company_ids=None):
        scope = self._management_scope({'company_ids': company_ids} if company_ids is not None else {})
        if key not in ('warehouse_id', 'customer_id', 'product_id', 'shade_id', 'calibre_id') or not isinstance(query, str) or len(query) > 100:
            raise ValidationError(_('Invalid reporting filter search.'))
        companies = scope['companies']
        if key == 'customer_id' and not any(self.env.user.has_group('gt_ceramic_dispatch_control.group_' + r)
                for r in ('warehouse_operator', 'dispatch_inspector', 'dispatch_manager', 'auditor')):
            groups = self.env['sale.order']._read_group([('company_id', 'in', companies),
                ('partner_id.commercial_partner_id.name', 'ilike', query)], ['partner_id'], [], limit=50)
            records = self.env['res.partner'].browse(list({partner.commercial_partner_id.id for partner, in groups if partner}))
        else:
            model = {'warehouse_id': 'stock.warehouse', 'customer_id': 'res.partner', 'product_id': 'product.product',
                     'shade_id': 'gt.ceramic.shade', 'calibre_id': 'gt.ceramic.calibre'}[key]
            domain = [('company_id', 'in', companies)]
            if key == 'customer_id':
                domain = ['|', ('company_id', '=', False), ('company_id', 'in', companies), ('parent_id', '=', False)]
            if key == 'product_id':
                products = self.env['gt.ceramic.profile'].with_context(active_test=False).search([('company_id', 'in', companies)]).product_id
                domain = [('id', 'in', products.ids)]
            search = ['|', ('name', 'ilike', query), ('code', 'ilike', query)] if key in ('shade_id', 'calibre_id') else [('display_name', 'ilike', query)]
            records = self.env[model].with_context(active_test=False).search(domain + search, limit=50)
        return [{'id': record.id, 'name': record.display_name} for record in records]

    @api.model
    def get_management_dashboard(self, filters=None, offset=0, grain='month', trend_metric='shipments'):
        self = self.with_context(tz=self.env.user.tz or 'UTC')
        scope = self._management_scope(filters)
        if type(offset) is not int or not 0 <= offset <= 1000000:
            raise ValidationError(_('Invalid attention queue page.'))
        if grain not in ('day', 'week', 'month') or trend_metric not in ('shipments', 'full_boxes', 'total_pieces', 'area_sqm', 'actual_pallets'):
            raise ValidationError(_('Unsupported shipment trend grouping or measure.'))
        pickings = self.env['stock.picking'].search(scope['open'], order='scheduled_date, id')
        pickings = pickings.with_context(_gt_ceramic_batch=ReadinessCache(self.env, pickings))
        statuses = defaultdict(list)
        attention = []
        warehouses = {}
        now = fields.Datetime.now()
        for picking in pickings:
            state = picking._ceramic_readiness()
            statuses[state['key']].append(picking.id)
            warehouse = picking.picking_type_id.warehouse_id
            key = (picking.company_id.id, warehouse.id)
            row = warehouses.setdefault(key, {'key': '%s:%s' % key, 'company': picking.company_id.display_name,
                'warehouse': warehouse.display_name or _('Unresolved warehouse'), 'open': 0, 'inspection': 0,
                'hard_blocked': 0, 'ready': 0, 'completed': 0, 'full_boxes': 0, 'area_sqm': 0,
                'actual_pallets': 0, 'mismatch_deliveries': 0, 'with_concession': 0,
                'domain': scope['open'] + [('picking_type_id.warehouse_id', '=', warehouse.id)]})
            row['open'] += 1
            row['inspection'] += state['key'] == 'awaiting_inspection'
            row['hard_blocked'] += state['key'] == 'hard_blocked'
            row['ready'] += state['key'] in ('ready', 'ready_concession')
            overdue = bool(picking.scheduled_date and picking.scheduled_date < now)
            if state['key'] not in ('ready', 'ready_concession') or overdue:
                attention.append({'id': picking.id, 'name': picking.name, 'customer': picking.partner_id.display_name,
                    'warehouse': row['warehouse'], 'scheduled': fields.Datetime.to_string(picking.scheduled_date),
                    'reason': state['reason'], 'status': dict(STATES)[state['key']],
                    'responsible': picking.user_id.display_name or _('Unassigned'), 'overdue': overdue,
                    'next_action': _('Review current verification and use the authorized workflow actions.')})
        selected_status = (filters or {}).get('dispatch_status')
        if selected_status:
            ids = set(statuses[selected_status])
            attention = [row for row in attention if row['id'] in ids]
        open_count = sum(len(ids) for ids in statuses.values())
        cards = [{'key': key, 'label': label, 'count': len(statuses[key]),
                  'model': 'stock.picking', 'domain': scope['open'] + [('ceramic_readiness', 'in', [key])]} for key, label in STATES]
        line_model = self.env['gt.ceramic.shipment.line']
        shipment_model = self.env['gt.ceramic.shipment']
        measure_names = ['full_boxes', 'loose_pieces', 'total_pieces', 'area_sqm', 'area_sqft']
        aggregates = line_model._read_group(scope['lines'], [], [m + ':sum' for m in measure_names])
        quantities = dict(zip(measure_names, aggregates[0] if aggregates else [0] * len(measure_names)))
        completed_count = shipment_model.search_count(scope['headers'])
        pallet_domain = [('content_ids', 'any', [('line_id', 'any', scope['lines'])])]
        pallet_count = self.env['gt.ceramic.shipment.pallet'].search_count(pallet_domain)
        selected_lines = line_model.search(scope['lines'])
        returned = selected_lines._return_totals()
        returned_area = sum(v['area_sqm'] for v in returned.values())
        quantity_cards = [{'key': name, 'label': label, 'value': quantities[name] or 0, 'unit': unit,
            'model': line_model._name, 'domain': scope['lines']} for name, label, unit in (
                ('full_boxes', _('Dispatched full boxes'), _('boxes')), ('loose_pieces', _('Dispatched loose pieces'), _('pieces')),
                ('total_pieces', _('Physical pieces dispatched'), _('pieces')), ('area_sqm', _('Dispatched area'), 'm2'),
                ('area_sqft', _('Dispatched area'), 'ft2'))]
        quantity_cards += [{'key': 'shipments', 'label': _('Completed shipments'), 'value': completed_count,
            'unit': _('shipments'), 'model': shipment_model._name, 'domain': scope['headers']},
            {'key': 'pallets', 'label': _('Actual pallet movements'), 'value': pallet_count, 'unit': _('movements'),
             'model': 'gt.ceramic.shipment.pallet', 'domain': pallet_domain},
            {'key': 'with_concession', 'label': _('Completed with concessions'),
             'value': shipment_model.search_count(scope['headers'] + [('with_concession', '=', True)]), 'unit': _('shipments'),
             'model': shipment_model._name, 'domain': scope['headers'] + [('with_concession', '=', True)]},
            {'key': 'net_area', 'label': _('Net delivered area - selected shipments, all linked returns'),
             'value': None if any(v['unallocated'] for v in returned.values()) else (quantities['area_sqm'] or 0) - returned_area, 'unit': 'm2',
             'model': line_model._name, 'domain': scope['lines']}]
        mismatch_model = self.env['gt.ceramic.exception']
        mismatch_groups = mismatch_model._read_group(scope['mismatch'], ['code', 'severity', 'state'], ['__count', 'picking_id:count_distinct'])
        mismatch_rows = [{'key': '%s:%s:%s' % (code, severity, state), 'code': code, 'severity': severity, 'state': state,
            'occurrences': count, 'deliveries': deliveries, 'model': mismatch_model._name,
            'domain': scope['mismatch'] + [('code', '=', code), ('severity', '=', severity), ('state', '=', state)]}
            for code, severity, state, count, deliveries in mismatch_groups]
        concession_model = self.env['gt.ceramic.concession']
        concession_groups = concession_model._read_group(scope['concession'], ['state'], ['__count'])
        concession_rows = [{'state': state, 'count': count, 'model': concession_model._name,
            'domain': scope['concession'] + [('state', '=', state)]} for state, count in concession_groups]
        decisions = concession_model._read_group(scope['concession'] + [('decision', '!=', False)], ['decision'], ['__count', 'decision_hours:avg'])
        decided = sum(row[1] for row in decisions)
        approved = sum(row[1] for row in decisions if row[0] == 'approved')
        decision_duration = sum(row[1] * row[2] for row in decisions) / decided if decided else None
        for company, warehouse, count, pallets in shipment_model._read_group(scope['headers'],
                ['company_id', 'warehouse_id'], ['__count', 'actual_pallets:sum']):
            key = (company.id, warehouse.id)
            row = warehouses.setdefault(key, {'key': '%s:%s' % key, 'company': company.display_name,
                'warehouse': warehouse.display_name or _('Unresolved warehouse'), 'open': 0, 'inspection': 0,
                'hard_blocked': 0, 'ready': 0, 'completed': 0, 'full_boxes': 0, 'area_sqm': 0, 'actual_pallets': 0,
                'mismatch_deliveries': 0, 'with_concession': 0,
                'domain': scope['headers'] + [('warehouse_id', '=', warehouse.id)]})
            row['completed'], row['actual_pallets'] = count, pallets
        for company, warehouse, boxes, area in line_model._read_group(scope['lines'],
                ['company_id', 'warehouse_id'], ['full_boxes:sum', 'area_sqm:sum']):
            warehouses[(company.id, warehouse.id)].update(full_boxes=boxes, area_sqm=area)
        pallet_groups = self.env['gt.ceramic.shipment.pallet']._read_group(pallet_domain, ['company_id', 'warehouse_id'], ['__count'])
        for company, warehouse, count in pallet_groups:
            warehouses[(company.id, warehouse.id)]['actual_pallets'] = count
        if scope['material']:
            populated = {(company.id, warehouse.id) for company, warehouse, count in pallet_groups}
            for key, row in warehouses.items():
                if key not in populated:
                    row['actual_pallets'] = 0
        for company, warehouse, count in mismatch_model._read_group(scope['mismatch'], ['company_id', 'warehouse_id'], ['picking_id:count_distinct']):
            if (company.id, warehouse.id) in warehouses:
                warehouses[(company.id, warehouse.id)]['mismatch_deliveries'] = count
        for company, warehouse, count in shipment_model._read_group(scope['headers'] + [('with_concession', '=', True)], ['company_id', 'warehouse_id'], ['__count']):
            warehouses[(company.id, warehouse.id)]['with_concession'] = count
        for (company_id, warehouse_id), row in warehouses.items():
            row['open_domain'] = scope['open'] + [('picking_type_id.warehouse_id', '=', warehouse_id)]
            row['completed_domain'] = scope['headers'] + [('warehouse_id', '=', warehouse_id)]
        recent = shipment_model.search_read(scope['headers'], ['id', 'name', 'customer_name', 'completed_at', 'full_boxes', 'area_sqm', 'actual_pallets'], limit=10, order='completed_at desc,id desc')
        return_domain = [('company_id', 'in', scope['companies'])]
        for op, value in scope['bounds']:
            return_domain.append(('completed_at', op, value))
        if scope['base'].get('product_id'):
            return_domain.append(('product_id', '=', scope['base']['product_id']))
        if scope['base'].get('customer_id'):
            return_domain.append(('partner_id.commercial_partner_id', '=', scope['base']['customer_id']))
        if scope['base'].get('warehouse_id'):
            return_domain.append(('picking_id.picking_type_id.warehouse_id', '=', scope['base']['warehouse_id']))
        if (filters or {}).get('shipment_id'):
            selected_shipment = shipment_model.browse(filters['shipment_id'])
            return_domain += [('product_id', 'in', selected_shipment.line_ids.product_id.ids),
                ('partner_id.commercial_partner_id', '=', selected_shipment.partner_id.id)]
        actual_returns = self.env['gt.ceramic.return.analysis'].search(return_domain)
        if any(scope['base'].get(key) for key in ('shade_id', 'calibre_id')) or (filters or {}).get('shipment_id'):
            # Match reliable allocations against frozen outbound material, never
            # the lot's mutable current classification. Unallocated returns stay
            # visible as uncertainty rather than producing a false exact zero.
            material_domain = [('company_id', 'in', scope['companies'])] + scope['material']
            if (filters or {}).get('shipment_id'):
                material_domain.append(('shipment_id', '=', filters['shipment_id']))
            matching_lines = line_model.search(material_domain)
            actual_returns = actual_returns.filtered(lambda row: not row.shipment_line_id or row.shipment_line_id in matching_lines)
            return_domain.append(('id', 'in', actual_returns.ids))
        return_area_period = sum(actual_returns.mapped('returned_area_sqm'))
        unallocated_period = actual_returns.filtered(lambda r: r.allocation_state == 'unallocated')
        consumed_domain = [('state', '=', 'consumed'), ('company_id', 'in', scope['companies'])]
        for key in ('warehouse_id', 'product_id'):
            if scope['base'].get(key):
                consumed_domain.append((key, '=', scope['base'][key]))
        if scope['base'].get('customer_id'):
            consumed_domain.append(('partner_id', '=', scope['base']['customer_id']))
        for dimension in ('shade', 'calibre'):
            if scope['base'].get(dimension + '_id'):
                master = self.env['gt.ceramic.' + dimension].browse(scope['base'][dimension + '_id'])
                consumed_domain += [('exception_id.' + dimension, '=', master.code), ('company_id', '=', master.company_id.id)]
        if (filters or {}).get('concession_state'):
            consumed_domain.append(('state', '=', filters['concession_state']))
        if (filters or {}).get('shipment_id'):
            consumed_domain.append(('picking_id', '=', shipment_model.browse(filters['shipment_id']).picking_id.id))
        for op, value in scope['bounds']:
            consumed_domain.append(('consumed_at', op, value))
        quantity_cards += [{'key': 'consumed', 'label': _('Consumed concessions - consumption date'), 'value': concession_model.search_count(consumed_domain),
            'unit': _('approvals'), 'model': concession_model._name, 'domain': consumed_domain},
            {'key': 'return_area', 'label': _('Net completed return area - return completion date'), 'value': None if unallocated_period else return_area_period,
             'unit': 'm2', 'model': 'gt.ceramic.return.analysis', 'domain': return_domain},
            {'key': 'return_pieces', 'label': _('Net completed return physical pieces - historical mapping'),
             'value': None if unallocated_period else sum(actual_returns.mapped('returned_physical_pieces')),
             'unit': _('pieces'), 'model': 'gt.ceramic.return.analysis', 'domain': return_domain}]
        return {'evaluated_at': fields.Datetime.to_string(now), 'companies': self.env['res.company'].browse(scope['companies']).mapped('display_name'),
            'inspection_domain': self._reporting_domain(scope['base']) + [('state', '=', 'awaiting_inspection')],
            'inspection_view_id': self.env.ref('gt_ceramic_dispatch_control.view_inspection_queue_list').id,
            'open_total': open_count, 'open_domain': scope['open'], 'cards': cards, 'quantities': quantity_cards,
            'attention': attention[offset:offset + 20], 'has_more': len(attention) > offset + 20, 'offset': offset,
            'warehouses': list(warehouses.values()), 'mismatches': mismatch_rows, 'concessions': concession_rows,
            'mismatch_history': sum(r['occurrences'] for r in mismatch_rows),
            'mismatch_current': mismatch_model.search_count(scope['mismatch'] + [('state', '=', 'open'), ('dispatch_id.is_current', '=', True), ('picking_id.state', 'not in', ['done', 'cancel'])]),
            'affected_deliveries': mismatch_model._read_group(scope['mismatch'], [], ['picking_id:count_distinct'])[0][0],
            'approval_rate': approved / decided * 100 if decided else None, 'decided_requests': decided,
            'decision_hours': decision_duration, 'concession_date_basis': scope['concession_timestamp'],
            'unallocated_returns': len(unallocated_period),
            'net_allocation_warning': any(v['unallocated'] for v in returned.values()), 'recent': recent,
            'trend': self._shipment_trend(scope, grain, trend_metric),
            'date_semantics': _('Open: scheduled delivery. Shipments: actual stock completion. Mismatches: detection. Concessions: selected request/decision/consumption basis. Returns: actual return completion. Net: selected outbound shipments less all reliably linked returns.'),
            'freshness': _('Live informational evaluation; final stock completion always rechecks under lock. Refreshing this dashboard creates no workflow records.')}

    def _shipment_trend(self, scope, grain, metric):
        group = 'completed_at:' + grain
        counts = self.env['gt.ceramic.shipment']._read_group(scope['headers'], [group], ['__count'])
        quantities = self.env['gt.ceramic.shipment.line']._read_group(scope['lines'], [group], ['full_boxes:sum', 'total_pieces:sum', 'area_sqm:sum'])
        rows = {}
        def period(value):
            value = value.date() if isinstance(value, datetime) else value
            return value.replace(day=1) if grain == 'month' else value - timedelta(days=value.weekday()) if grain == 'week' else value
        for when, count in counts:
            rows.setdefault(period(when), {}).update(shipments=count)
        pallet_domain = [('content_ids', 'any', [('line_id', 'any', scope['lines'])])]
        if metric == 'actual_pallets':
            for when, count in self.env['gt.ceramic.shipment.pallet']._read_group(pallet_domain, [group], ['__count']):
                rows.setdefault(period(when), {})['actual_pallets'] = count
        for when, boxes, pieces, area in quantities:
            rows.setdefault(period(when), {}).update(full_boxes=boxes, total_pieces=pieces, area_sqm=area)
        today = fields.Date.context_today(self)
        start = fields.Date.to_date(scope['base'].get('date_from')) if scope['base'].get('date_from') else (min(rows) if rows else today - timedelta(days=29))
        end = fields.Date.to_date(scope['base'].get('date_to')) if scope['base'].get('date_to') else today
        cursor, end = period(start), period(end)
        result = []
        while cursor <= end:
            if len(result) >= 730:
                raise ValidationError(_('Select a shorter date range or a broader trend grouping.'))
            result.append({'label': cursor.isoformat(), 'value': rows.get(cursor, {}).get(metric, 0)})
            if grain == 'month':
                cursor = (cursor.replace(day=28) + timedelta(days=4)).replace(day=1)
            else:
                cursor += timedelta(days=7 if grain == 'week' else 1)
        maximum = max([row['value'] for row in result] or [0])
        for row in result:
            row['percent'] = row['value'] / maximum * 100 if maximum else 0
            start = fields.Date.to_date(row['label'])
            stop = ((start.replace(day=28) + timedelta(days=4)).replace(day=1) if grain == 'month'
                    else start + timedelta(days=7 if grain == 'week' else 1))
            zone = pytz.timezone(self.env.user.tz or 'UTC')
            utc = lambda day: fields.Datetime.to_string(zone.localize(datetime.combine(day, datetime.min.time())).astimezone(pytz.UTC).replace(tzinfo=None))
            row['domain'] = (pallet_domain if metric == 'actual_pallets' else scope['headers'] if metric == 'shipments' else scope['lines']) + [
                ('completed_at', '>=', utc(start)), ('completed_at', '<', utc(stop))]
        return {'grain': grain, 'metric': metric, 'rows': result, 'unit': {'shipments': 'shipments', 'full_boxes': 'boxes', 'total_pieces': 'pieces', 'area_sqm': 'm2', 'actual_pallets': 'pallet movements'}[metric],
                'model': 'gt.ceramic.shipment.pallet' if metric == 'actual_pallets' else 'gt.ceramic.shipment' if metric == 'shipments' else 'gt.ceramic.shipment.line',
                'domain': pallet_domain if metric == 'actual_pallets' else scope['headers'] if metric == 'shipments' else scope['lines']}
