# Copyright 2026 Golok Technology. License OPL-1.
from datetime import datetime, timedelta
import json
import logging
import hashlib
from pathlib import Path
import time

from lxml import etree
from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from .common import CeramicCase
from .test_phase3 import TestPhase3

_logger = logging.getLogger(__name__)
_logger.info('P5 loaded test source SHA256: %s', hashlib.sha256(Path(__file__).read_bytes()).hexdigest())


@tagged('post_install', '-at_install')
class TestPhase5(CeramicCase):
    prepared = TestPhase3.prepared
    document = TestPhase3.document
    observe = TestPhase3.observe
    recount = TestPhase3.recount
    ready = TestPhase3.ready
    verified = TestPhase3.verified

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'Inspection reporting customer'})
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1)
        for user in (cls.operator, cls.inspector, cls.dispatch_manager, cls.auditor, cls.sales):
            user.write({'group_ids': [Command.link(cls.env.ref('stock.group_stock_user').id)]})
        cls.sales.write({'group_ids': [Command.link(cls.env.ref('sales_team.group_sale_salesman').id)]})

    def setUp(self):
        super().setUp()
        self.metadata = self.make_metadata()
        self.reporting = self.env['gt.ceramic.dispatch'].with_user(self.operator)

    def test_empty_authorized_dashboard(self):
        data = self.reporting.get_inspection_dashboard()
        self.assertEqual((data['total'], data['queue'], data['cards']), (0, [], []))
        self.assertIn('Not final dispatch readiness', data['scope'])
        self.assertIn('management dashboard', data['unavailable'])

    def test_configuration_only_cannot_call_reporting(self):
        for method in ('get_inspection_dashboard', 'get_inspection_filter_options', 'action_inspection_reporting'):
            with self.assertRaises(AccessError):
                getattr(self.reporting.with_user(self.manager), method)()

    def test_combined_roles_allow_reporting_without_state_authority(self):
        self.manager.write({'group_ids': [Command.link(self.env.ref('gt_ceramic_dispatch_control.group_auditor').id)]})
        with self.assertRaises(AccessError):
            self.reporting.with_user(self.manager).get_inspection_dashboard()
        self.manager.write({'group_ids': [Command.link(self.env.ref('stock.group_stock_user').id)]})
        data = self.reporting.with_user(self.manager).get_inspection_dashboard()
        self.assertEqual(data['total'], 0)
        doc = self.document()
        with self.assertRaises(AccessError):
            doc.with_user(self.auditor).action_submit()

    def test_filter_types_and_unknown_keys_rejected(self):
        for filters in ([], {'domain': []}, {'company_ids': []}, {'company_ids': [True]},
                        {'warehouse_id': '1'}, {'product_id': 0}, {'date_from': True}, {'date_from': 0}, {'date_to': []}, {'date_to': 'bad-date'},
                        {'date_from': '2026-12-20', 'date_to': '2026-12-01'}):
            with self.assertRaises(ValidationError):
                self.reporting.get_inspection_dashboard(filters)
        for offset in (-1, True, '0', 1000001):
            with self.assertRaises(ValidationError):
                self.reporting.get_inspection_dashboard(offset=offset)

    def test_cross_company_filter_rejected(self):
        with self.assertRaises(AccessError):
            self.reporting.get_inspection_dashboard({'company_ids': [self.other_company.id]})
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.other_company.id)], limit=1)
        if not warehouse:
            warehouse = self.env['stock.warehouse'].create({'name': 'Report Company B', 'code': 'RPB', 'company_id': self.other_company.id})
        with self.assertRaises(AccessError):
            self.reporting.get_inspection_dashboard({'warehouse_id': warehouse.id})

    def test_real_selected_company_scopes_and_identical_master_codes(self):
        self.document()
        company = self.other_company
        self.operator.write({'company_ids': [Command.set((self.company | company).ids)]})
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', company.id)], limit=1)
        if not warehouse:
            warehouse = self.env['stock.warehouse'].create({'name': 'Isolated reporting warehouse', 'code': 'IRB', 'company_id': company.id})
        env = self.env(context=dict(self.env.context, allowed_company_ids=company.ids))
        env['gt.ceramic.profile'].create({'company_id': company.id, 'product_id': self.product.id,
            'length_mm': 600, 'width_mm': 600, 'pieces_per_box': 4, 'boxes_per_pallet': 40})
        shade = env['gt.ceramic.shade'].create({'company_id': company.id, 'code': self.shade.code, 'name': 'Company B shade'})
        calibre = env['gt.ceramic.calibre'].create({'company_id': company.id, 'code': self.calibre.code, 'name': 'Company B calibre'})
        lot = env['stock.lot'].create({'company_id': company.id, 'product_id': self.product.id, 'name': 'Company B reporting lot'})
        env['gt.ceramic.lot.profile'].create({'company_id': company.id, 'lot_id': lot.id,
            'shade_id': shade.id, 'calibre_id': calibre.id, 'production_batch': 'B-REPORT'})
        order = env['sale.order'].create({'partner_id': self.partner.id, 'company_id': company.id, 'warehouse_id': warehouse.id})
        env['sale.order.line'].create({'order_id': order.id, 'product_id': self.product.id, 'product_uom_qty': 8})
        order.action_confirm()
        picking = order.picking_ids
        move = picking.move_ids
        env['stock.move.line'].create({'picking_id': picking.id, 'move_id': move.id, 'product_id': self.product.id,
            'lot_id': lot.id, 'quantity': 8, 'picked': True, 'uom_id': self.product.uom_id.id,
            'location_id': move.location_id.id, 'location_dest_id': move.location_dest_id.id})
        picking.with_user(self.operator).action_ceramic_prepare()
        report = self.reporting.with_context(allowed_company_ids=(self.company | company).ids)
        self.assertEqual(report.get_inspection_dashboard()['total'], 1)
        self.assertEqual(report.get_inspection_dashboard({'company_ids': company.ids})['total'], 1)
        both = {'company_ids': (self.company | company).ids}
        self.assertEqual(report.get_inspection_dashboard(both)['total'], 2)
        self.assertEqual(report.get_inspection_dashboard(dict(both, shade_id=shade.id))['total'], 1)
        self.assertEqual(report.get_inspection_dashboard(dict(both, shade_id=self.shade.id))['total'], 1)
        self.assertEqual(report.get_inspection_dashboard(dict(both, calibre_id=calibre.id))['total'], 1)
        with self.assertRaises(AccessError):
            report.with_context(allowed_company_ids=self.company.ids).get_inspection_dashboard({'company_ids': company.ids})

    def test_missing_filter_record_rejected(self):
        with self.assertRaises(AccessError):
            self.reporting.get_inspection_dashboard({'customer_id': 2147483647})

    def test_sales_dashboard_respects_sales_order_access(self):
        # Standard stock users intentionally have read access to all Sales
        # Orders. Use the real personal-sales role to test its narrower scope.
        self.sales.write({'group_ids': [Command.unlink(self.env.ref('stock.group_stock_user').id)]})
        doc = self.document()
        self.assertEqual(self.reporting.with_user(self.sales).get_inspection_dashboard()['total'], 0)
        with self.assertRaises(AccessError):
            self.reporting.with_user(self.sales).get_inspection_dashboard({'customer_id': self.partner.id})
        doc.sale_ids.sudo().user_id = self.sales
        data = self.reporting.with_user(self.sales).get_inspection_dashboard({'customer_id': self.partner.id})
        self.assertEqual(data['total'], 1)

    def test_revision_counts_and_drilldowns_reconcile(self):
        doc = self.verified()
        doc.with_user(self.dispatch_manager).write({'reason': 'Correct physical data'})
        doc.with_user(self.dispatch_manager).action_replace()
        data = self.reporting.get_inspection_dashboard()
        self.assertEqual(data['total'], 1)
        self.assertEqual(sum(c['count'] for c in data['cards']), 1)
        for card in data['cards']:
            self.assertEqual(self.reporting.search_count(card['domain']), card['count'])
        self.assertEqual(self.reporting.search_count(data['domain']), data['total'])
        self.assertEqual(data['warehouses'][0]['total'], 1)

    def test_completed_and_cancelled_verifications_excluded(self):
        doc = self.verified()
        self.add_stock(quantity=8)
        doc.picking_id.sudo()._action_done()
        other = self.document()
        other.picking_id.sudo().action_cancel()
        self.assertEqual(self.reporting.get_inspection_dashboard()['total'], 0)

    def test_customer_warehouse_and_product_scope(self):
        doc = self.document()
        selected = {'warehouse_id': self.warehouse.id, 'customer_id': self.partner.id, 'product_id': self.product.id,
                    'shade_id': self.shade.id, 'calibre_id': self.calibre.id}
        self.assertEqual(self.reporting.get_inspection_dashboard(selected)['total'], 1)
        customer = self.env['res.partner'].create({'name': 'Unrelated customer'})
        self.assertEqual(self.reporting.get_inspection_dashboard({'customer_id': customer.id})['total'], 0)
        product = self.env['product.product'].create({'name': 'Unrelated product'})
        self.assertEqual(self.reporting.get_inspection_dashboard({'product_id': product.id})['total'], 0)
        self.assertEqual(self.reporting.search_count(self.reporting.action_inspection_reporting(selected)['domain']), 1)
        self.assertEqual(doc.warehouse_id, self.warehouse)

    def test_shade_and_calibre_must_match_same_line(self):
        picking = self.prepared(qty=4)
        shade = self.env['gt.ceramic.shade'].with_user(self.manager).create({'company_id': self.company.id, 'name': 'Other shade', 'code': 'OTHER-S'})
        calibre = self.env['gt.ceramic.calibre'].with_user(self.manager).create({'company_id': self.company.id, 'name': 'Other calibre', 'code': 'OTHER-C'})
        lot = self.make_lot(name='REPORT-OTHER-LOT')
        self.make_metadata(lot_id=lot.id, shade_id=shade.id, calibre_id=calibre.id)
        move = picking.move_ids
        self.env['stock.move.line'].create({'picking_id': picking.id, 'move_id': move.id,
            'product_id': self.product.id, 'lot_id': lot.id, 'quantity': 4, 'uom_id': self.product.uom_id.id,
            'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id, 'picked': True})
        doc = self.document(picking)
        self.assertEqual(len(doc.line_ids), 2)
        # Both codes exist on this picking, but not on one product/lot bucket.
        self.assertEqual(self.reporting.get_inspection_dashboard({'shade_id': self.shade.id, 'calibre_id': calibre.id})['total'], 0)
        self.assertEqual(self.reporting.get_inspection_dashboard({'shade_id': shade.id, 'calibre_id': calibre.id})['total'], 1)

    def test_timezone_uses_scheduled_date_half_open_boundaries(self):
        self.operator.tz = 'Asia/Kolkata'
        doc = self.document()
        filters = {'date_from': '2026-12-11', 'date_to': '2026-12-11'}
        for timestamp, expected in [('2026-12-10 18:29:59', 0), ('2026-12-10 18:30:00', 1),
                                    ('2026-12-11 18:29:59', 1), ('2026-12-11 18:30:00', 0)]:
            doc.picking_id.sudo().scheduled_date = timestamp
            self.assertEqual(self.reporting.get_inspection_dashboard(filters)['total'], expected)

    def test_waiting_uses_submission_and_real_schedule(self):
        doc = self.ready().with_user(self.operator)
        now = fields.Datetime.now()
        doc.sudo()._set({'submitted_at': now - timedelta(hours=3)})
        doc.picking_id.sudo().scheduled_date = now - timedelta(hours=1)
        data = self.reporting.get_inspection_dashboard()
        self.assertAlmostEqual(data['queue'][0]['waiting_hours'], 3, places=1)
        self.assertTrue(data['queue'][0]['overdue'])
        self.assertEqual(data['queue'][0]['boxes'], 2)
        self.assertEqual(data['queue'][0]['pallets'], 0)

    def test_missing_schedule_does_not_invent_deadline(self):
        doc = self.ready().with_user(self.operator)
        # Standard Odoo may require a schedule on persistence; an in-memory
        # missing schedule still exercises the reporting compute defensively.
        transient = self.env['gt.ceramic.dispatch'].new({'state': 'awaiting_inspection', 'is_current': True})
        transient._compute_queue()
        self.assertFalse(transient.inspection_overdue)
        self.assertEqual(transient.inspection_wait_hours, 0)
        self.assertTrue(doc.submitted_at)

    def test_refresh_is_read_only_and_not_dispatch_authorization(self):
        doc = self.ready().with_user(self.operator)
        before = (doc.state, doc.transition_history, self.env['gt.ceramic.verification.snapshot'].search_count([]),
                  self.env['mail.activity'].search_count([]), self.env['stock.quant'].search([]).read(['quantity', 'reserved_quantity']))
        for _ in range(2):
            self.reporting.get_inspection_dashboard()
        after = (doc.state, doc.transition_history, self.env['gt.ceramic.verification.snapshot'].search_count([]),
                 self.env['mail.activity'].search_count([]), self.env['stock.quant'].search([]).read(['quantity', 'reserved_quantity']))
        self.assertEqual(before, after)

    def test_stale_queue_evaluation_is_live_and_non_mutating(self):
        doc = self.ready().with_user(self.operator)
        doc.picking_id.sudo().move_line_ids.quantity = 4
        data = self.reporting.get_inspection_dashboard()
        self.assertEqual(data['freshness'], [{'id': doc.id, 'state': 'stale'}])
        self.assertEqual(doc.state, 'awaiting_inspection')

    def test_options_use_authorized_open_records(self):
        self.document()
        options = self.reporting.get_inspection_filter_options()
        self.assertIn(self.partner.id, [r['id'] for r in options['customer_id']])
        self.assertIn(self.product.id, [r['id'] for r in options['product_id']])
        self.assertEqual([r['id'] for r in options['company_ids']], [self.company.id])

    def test_backend_reporting_views_for_roles(self):
        for user in (self.operator, self.inspector, self.dispatch_manager, self.auditor, self.sales):
            for xmlid, kind in [('view_inspection_queue_list', 'list'), ('view_inspection_queue_search', 'search'),
                                ('view_inspection_warehouse_graph', 'graph'), ('view_inspection_warehouse_pivot', 'pivot')]:
                view = self.env.ref('gt_ceramic_dispatch_control.' + xmlid)
                arch = self.reporting.with_user(user).get_view(view.id, kind)['arch']
                self.assertEqual(etree.fromstring(arch).tag, kind)
        self.assertEqual(self.env.ref('gt_ceramic_dispatch_control.action_dispatch_inspection').view_id,
                         self.env.ref('gt_ceramic_dispatch_control.view_inspection_queue_list'))

    def test_real_backend_asset_bundle_build(self):
        bundle = self.env['ir.qweb']._get_asset_bundle('web.assets_backend')
        javascript = bytes(bundle.js().raw).decode()
        styles = b''.join(bytes(attachment.raw) for attachment in bundle.css()).decode()
        self.assertIn('gt_ceramic_dispatch_control.inspection_dashboard', javascript)
        self.assertIn('gt_ceramic_dispatch_control.InspectionDashboard', javascript)
        self.assertIn('.gt_ceramic_dashboard', styles)
        self.assertFalse(bundle.css_errors)

    def test_dashboard_returns_serializable_bounded_data_and_measurement(self):
        for _ in range(25):
            self.ready()
        self.env.flush_all()
        started, queries = time.perf_counter(), self.env.cr.sql_log_count
        first = self.reporting.get_inspection_dashboard()
        elapsed, query_count = time.perf_counter() - started, self.env.cr.sql_log_count - queries
        second = self.reporting.get_inspection_dashboard(offset=20)
        self.assertEqual((first['total'], len(first['queue']), first['has_more']), (25, 20, True))
        self.assertEqual((len(second['queue']), second['has_more']), (5, False))
        self.assertFalse({r['id'] for r in first['queue']} & {r['id'] for r in second['queue']})
        json.dumps(first)
        _logger.info('P5 measured dashboard: 25 submitted deliveries, 20-row page, %.3f seconds, %s SQL queries; warm ORM fixture transaction', elapsed, query_count)
