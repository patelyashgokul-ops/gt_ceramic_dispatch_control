# Copyright 2026 Golok Technology. License OPL-1.
"""Read-only inspection reporting, independent of dispatch authorization."""
from datetime import datetime, time, timedelta
import logging

import pytz
from pytz.exceptions import InvalidTimeError, UnknownTimeZoneError

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

_logger = logging.getLogger(__name__)
ROLES = ('warehouse_operator', 'dispatch_inspector', 'dispatch_manager', 'auditor', 'sales_user')


class DispatchReporting(models.Model):
    _inherit = 'gt.ceramic.dispatch'

    scheduled_date = fields.Datetime(related='picking_id.scheduled_date', readonly=True)
    inspection_wait_hours = fields.Float(string='Inspection Waiting Hours', compute='_compute_queue', compute_sudo=False)
    inspection_boxes = fields.Integer(string='Submitted Full Boxes', compute='_compute_queue', compute_sudo=False)
    inspection_overdue = fields.Boolean(string='Scheduled Dispatch Overdue', compute='_compute_queue', compute_sudo=False)

    @api.depends('state', 'submitted_at', 'scheduled_date', 'observation_ids.boxes', 'is_current', 'picking_id.state')
    def _compute_queue(self):
        now = fields.Datetime.now()
        for doc in self:
            waiting = doc.is_current and doc.state == 'awaiting_inspection' and doc.picking_id.state not in ('done', 'cancel')
            doc.inspection_wait_hours = max(0, (now - doc.submitted_at).total_seconds() / 3600) if waiting and doc.submitted_at else 0
            doc.inspection_overdue = bool(waiting and doc.scheduled_date and doc.scheduled_date < now)
            doc.inspection_boxes = sum(doc.observation_ids.mapped('boxes')) if waiting else 0

    @api.model
    def _reporting_authorize(self):
        if not any(self.env.user.has_group('gt_ceramic_dispatch_control.group_' + role) for role in ROLES):
            raise AccessError(_('An operational ceramic reporting role is required.'))
        self.check_access('read')

    @api.model
    def _reporting_domain(self, filters=None):
        self._reporting_authorize()
        if filters is None:
            filters = {}
        allowed = {'company_ids', 'warehouse_id', 'customer_id', 'product_id', 'shade_id', 'calibre_id', 'date_from', 'date_to'}
        if not isinstance(filters, dict) or set(filters) - allowed:
            raise ValidationError(_('Unsupported reporting filters.'))
        companies = filters.get('company_ids', [self.env.company.id])
        if (not isinstance(companies, list) or not companies or any(type(i) is not int or i <= 0 for i in companies)
                or len(set(companies)) != len(companies)):
            raise ValidationError(_('Select valid companies.'))
        if set(companies) - set(self.env.companies.ids):
            raise AccessError(_('Selected companies are outside the active authorized scope.'))
        domain = [('company_id', 'in', companies), ('is_current', '=', True),
                  ('picking_id.state', 'not in', ['done', 'cancel']), ('state', 'not in', ['cancelled', 'superseded'])]
        sales_only = not any(self.env.user.has_group('gt_ceramic_dispatch_control.group_' + role) for role in ROLES if role != 'sales_user')
        if sales_only:
            domain.append(('sale_ids', 'any', [('id', 'access', 'read')]))
        line_domain = []
        for key, model, field in (
            ('warehouse_id', 'stock.warehouse', 'warehouse_id'),
            ('customer_id', 'res.partner', 'partner_id'),
            ('product_id', 'product.product', 'product_id'),
            ('shade_id', 'gt.ceramic.shade', 'shade'),
            ('calibre_id', 'gt.ceramic.calibre', 'calibre'),
        ):
            value = filters.get(key)
            if value is None or value is False or value == '':
                continue
            if type(value) is not int or value <= 0:
                raise ValidationError(_('Filter identifiers must be positive integers.'))
            record = self.env[model].browse(value).exists()
            if not record:
                raise AccessError(_('Selected filter is unavailable.'))
            record.check_access('read')
            if record.company_id and record.company_id.id not in companies:
                raise AccessError(_('Selected filter belongs to another company.'))
            if key == 'customer_id' and sales_only and not self.env['sale.order'].search_count([
                    ('company_id', 'in', companies), ('partner_id.commercial_partner_id', '=', record.commercial_partner_id.id)]):
                raise AccessError(_('Selected customer has no authorized sales order in this scope.'))
            if key in ('product_id', 'shade_id', 'calibre_id'):
                line_domain.append((field, '=', record.code if key in ('shade_id', 'calibre_id') else record.id))
                if key in ('shade_id', 'calibre_id'):
                    line_domain.append(('company_id', '=', record.company_id.id))
            else:
                domain.append((field, '=', record.id))
        # One correlated relation domain keeps product, shade and calibre on the SAME line.
        if line_domain:
            domain.append(('line_ids', 'any', line_domain))
        start, end = filters.get('date_from'), filters.get('date_to')
        if any(not (v is None or v is False or v == '') and (not isinstance(v, str) or len(v) != 10) for v in (start, end)):
            raise ValidationError(_('Enter dates as YYYY-MM-DD.'))
        try:
            dates = [fields.Date.to_date(v) if v else None for v in (start, end)]
            if dates[0] and dates[1] and dates[0] > dates[1]:
                raise ValueError()
            zone = pytz.timezone(self.env.user.tz or 'UTC')
            for value, operator, advance in ((dates[0], '>=', False), (dates[1], '<', True)):
                if value:
                    day = value + timedelta(days=1) if advance else value
                    utc = zone.localize(datetime.combine(day, time.min)).astimezone(pytz.UTC).replace(tzinfo=None)
                    domain.append(('picking_id.scheduled_date', operator, fields.Datetime.to_string(utc)))
        except (ValueError, TypeError, OverflowError, InvalidTimeError, UnknownTimeZoneError) as exc:
            raise ValidationError(_('Enter a valid local date range.')) from exc
        return domain

    @api.model
    def get_inspection_filter_options(self, company_ids=None):
        domain = self._reporting_domain({'company_ids': company_ids} if company_ids is not None else {})
        companies = company_ids if company_ids is not None else [self.env.company.id]
        def options(model, field, scope):
            return [{'id': record.id, 'name': record.display_name} for record, in
                    self.env[model]._read_group(scope, [field], [], limit=200) if record]
        return {
            'company_ids': [{'id': c.id, 'name': c.display_name} for c in self.env.companies],
            'warehouse_id': options(self._name, 'warehouse_id', domain),
            'customer_id': options(self._name, 'partner_id', domain),
            'product_id': options('gt.ceramic.dispatch.line', 'product_id', [('dispatch_id', 'any', domain)]),
            'shade_id': self.env['gt.ceramic.shade'].search_read([('company_id', 'in', companies)], ['id', 'name', 'code'], limit=200),
            'calibre_id': self.env['gt.ceramic.calibre'].search_read([('company_id', 'in', companies)], ['id', 'name', 'code'], limit=200),
        }

    @api.model
    def get_inspection_dashboard(self, filters=None, offset=0):
        domain = self._reporting_domain(filters)
        if type(offset) is not int or offset < 0 or offset > 1000000:
            raise ValidationError(_('Invalid attention queue offset.'))
        groups = self._read_group(domain, ['state'], ['__count'])
        cards = [{'key': state, 'label': dict(self._fields['state'].selection)[state], 'count': count,
                  'domain': domain + [('state', '=', state)]} for state, count in groups]
        waiting = domain + [('state', '=', 'awaiting_inspection')]
        warehouse_rows = self._read_group(domain, ['company_id', 'warehouse_id', 'state'], ['__count'])
        warehouses = {}
        for company, warehouse, state, count in warehouse_rows:
            key = (company.id, warehouse.id)
            row = warehouses.setdefault(key, {'key': '%s:%s' % key, 'company': company.display_name,
                'warehouse': warehouse.display_name if warehouse else _('Unresolved warehouse'), 'total': 0,
                'awaiting_inspection': 0, 'discrepancy_found': 0,
                'domain': domain + [('company_id', '=', company.id), ('warehouse_id', '=', warehouse.id)]})
            row['total'] += count
            if state in ('awaiting_inspection', 'discrepancy_found'):
                row[state] += count
        records = self.search(waiting, order='submitted_at asc, id asc', limit=21, offset=offset)
        rows = []
        for doc in records[:20]:
            doc._authorize()
            rows.append({'id': doc.id, 'name': doc.name, 'delivery': doc.picking_id.display_name,
                'customer': doc.partner_id.display_name, 'warehouse': doc.warehouse_id.display_name or _('Unresolved warehouse'),
                'operator': doc.operator_id.display_name, 'inspector': doc.inspector_id.display_name or _('Unassigned'),
                'submitted_at': fields.Datetime.to_string(doc.submitted_at),
                'scheduled_date': fields.Datetime.to_string(doc.scheduled_date),
                'waiting_hours': round(doc.inspection_wait_hours, 2), 'boxes': doc.inspection_boxes,
                'pallets': doc.actual_pallet_count, 'overdue': doc.inspection_overdue,
                'schedule_known': bool(doc.scheduled_date)})
        # Evaluate only the page in real time; never transition records on a read.
        freshness = []
        for doc in records[:20]:
            try:
                current = doc._current_freshness()
                freshness.append({'id': doc.id, 'state': 'current' if current else 'stale'})
            except AccessError:
                raise
            except Exception:
                _logger.exception('Inspection freshness evaluation failed for dispatch %s', doc.id)
                freshness.append({'id': doc.id, 'state': 'attention_required'})
        status = {row['id']: row['state'] for row in freshness}
        for row in rows:
            row['freshness'] = status[row['id']]
        return {'evaluated_at': fields.Datetime.to_string(fields.Datetime.now()),
                'companies': self.env['res.company'].browse((filters or {}).get('company_ids', [self.env.company.id])).mapped('display_name'),
                'total': sum(card['count'] for card in cards), 'cards': cards, 'warehouses': list(warehouses.values()),
                'queue': rows, 'has_more': len(records) > 20, 'offset': offset, 'freshness': freshness,
                'domain': domain, 'inspection_domain': waiting,
                'scope': 'Current open physical verification revisions; scheduled delivery dates in your timezone. Not final dispatch readiness.',
                'freshness_scope': 'Cards show recorded workflow states. Queue freshness is evaluated live for the displayed page only; opening a verification rechecks freshness.',
                'unavailable': 'This inspection-only compatibility endpoint excludes completed shipments. Use the management dashboard for shipment and concession analytics.'}

    @api.model
    def action_inspection_reporting(self, filters=None, state=None):
        domain = self._reporting_domain(filters)
        if state is not None:
            if not isinstance(state, str) or state not in dict(self._fields['state'].selection):
                raise ValidationError(_('Invalid verification state.'))
            domain.append(('state', '=', state))
        return {'type': 'ir.actions.act_window', 'name': _('Physical Verification Reporting'),
                'res_model': self._name, 'view_mode': 'list,form', 'domain': domain}
