# Copyright 2026 Golok Technology. License OPL-1.
import json
import logging
import time
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from .common import CeramicCase
from .test_phase3 import TestPhase3
from .test_phase2 import TestPhase2


@tagged('post_install', '-at_install')
class TestPhase5Complete(CeramicCase):
    returned = TestPhase2.returned
    prepared = TestPhase3.prepared
    document = TestPhase3.document
    observe = TestPhase3.observe
    pallet = TestPhase3.pallet
    recount = TestPhase3.recount
    ready = TestPhase3.ready
    verified = TestPhase3.verified

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'Completed Ceramic Customer', 'street': '17 Ceramic Avenue', 'city': 'Morbi'})
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1)
        for user in (cls.operator, cls.inspector, cls.dispatch_manager, cls.auditor, cls.sales):
            user.write({'group_ids': [Command.link(cls.env.ref('stock.group_stock_user').id)]})
        cls.sales.write({'group_ids': [Command.link(cls.env.ref('sales_team.group_sale_salesman').id)]})

    def setUp(self):
        super().setUp()
        self.metadata = self.make_metadata()

    def completed(self, qty=8, ordered=None, pallet=False):
        self.add_stock(quantity=qty)
        doc = self.document(qty=qty, ordered=ordered or qty)
        physical_pallet = self.pallet(doc) if pallet else self.env['gt.ceramic.dispatch.pallet']
        doc = self.ready(doc, pallet_id=physical_pallet.id if physical_pallet else False)
        self.assertTrue(doc.action_verify())
        doc.picking_id.sudo()._action_done()
        shipment = self.env['gt.ceramic.shipment'].search([('picking_id', '=', doc.picking_id.id)])
        self.assertEqual(len(shipment), 1)
        return shipment

    def approved_deviation(self, approve=True):
        shade = self.env['gt.ceramic.shade'].create({'company_id': self.company.id, 'name': 'Alternative actual shade', 'code': 'S02'})
        lot = self.make_lot(name='ACTUAL-S02')
        self.make_metadata(lot_id=lot.id, shade_id=shade.id)
        self.add_stock(lot=lot, quantity=8)
        doc = self.document(lot=lot, ceramic_shade_id=self.shade.id)
        doc = self.ready(doc)
        self.assertTrue(doc.action_verify_for_concession())
        issue = doc.exception_ids.filtered(lambda e: e.severity == 'concession')
        self.assertEqual(len(issue), 1)
        request = self.env['gt.ceramic.concession'].with_user(self.operator).create({
            'exception_id': issue.id, 'manager_id': self.dispatch_manager.id, 'reason': 'Customer accepted this shipment-specific shade.'})
        attachment = self.env['ir.attachment'].with_user(self.operator).create({
            'name': 'PRIVATE-CUSTOMER-ACCEPTANCE.txt', 'raw': b'CONFIDENTIAL-ACCEPTANCE-ONLY',
            'res_model': request._name, 'res_id': request.id, 'company_id': self.company.id})
        request.action_submit()
        if approve:
            request.with_user(self.dispatch_manager).action_approve()
        return doc, request, attachment

    def test_normal_completion_snapshot_and_dashboard(self):
        shipment = self.completed(pallet=True)
        self.assertEqual((shipment.full_boxes, shipment.loose_pieces, shipment.total_pieces, shipment.actual_pallets), (2, 0, 8, 1))
        self.assertAlmostEqual(shipment.area_sqm, 2.88)
        self.assertEqual(shipment.line_ids.lot_name, self.lot.name)
        self.assertEqual(shipment.content_ids.full_boxes, 2)
        data = self.env['gt.ceramic.dispatch'].with_user(self.operator).get_management_dashboard()
        values = {row['key']: row['value'] for row in data['quantities']}
        self.assertEqual((data['open_total'], values['shipments'], values['full_boxes'], values['pallets']), (0, 1, 2, 1))
        self.assertEqual(sum(row['value'] for row in data['trend']['rows']), 1)

    def test_unverified_delivery_and_direct_done_are_blocked(self):
        picking = self.prepared()
        for operation in (lambda: picking._action_done(), lambda: picking.move_ids._action_done(),
                          lambda: picking.move_ids.write({'state': 'done'}), lambda: picking.write({'state': 'done'})):
            with self.assertRaises((ValidationError, AccessError)), self.env.cr.savepoint():
                operation()
        self.assertEqual(self.env['gt.ceramic.shipment'].search_count([]), 0)
        self.assertNotEqual(picking.state, 'done')

    def test_approved_deviation_consumes_only_after_completion(self):
        doc, request, evidence = self.approved_deviation()
        self.assertEqual(doc.picking_id._ceramic_readiness()['key'], 'ready_concession')
        self.assertEqual(request.state, 'approved')
        self.assertEqual(self.env['gt.ceramic.shipment'].search_count([]), 0)
        doc.picking_id.sudo()._action_done()
        shipment = self.env['gt.ceramic.shipment'].search([('picking_id', '=', doc.picking_id.id)])
        self.assertEqual(request.state, 'consumed')
        self.assertTrue(shipment.with_concession)
        self.assertEqual(shipment.line_ids.shade, 'S02')
        self.assertEqual(shipment.line_ids.expected_shade, self.shade.code)
        self.assertEqual(doc.line_ids.requirement_id.ceramic_shade_id, self.shade)
        self.assertFalse(doc.line_ids.requirement_id._baseline()['conflict'])
        self.assertEqual(doc.line_ids.requirement_id._baseline()['shade_ids'], self.shade.ids)

    def test_rejected_and_pending_concessions_cannot_complete(self):
        doc, request, evidence = self.approved_deviation(approve=False)
        self.assertEqual(doc.picking_id._ceramic_readiness()['key'], 'awaiting_concession')
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            doc.picking_id.sudo()._action_done()
        request.with_user(self.dispatch_manager).action_reject()
        self.assertEqual(doc.picking_id._ceramic_readiness()['key'], 'concession_rejected')
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            doc.picking_id.sudo()._action_done()

    def test_customer_html_is_frozen_and_excludes_internal_evidence(self):
        doc, request, evidence = self.approved_deviation()
        doc.picking_id.sudo()._action_done()
        shipment = self.env['gt.ceramic.shipment'].search([('picking_id', '=', doc.picking_id.id)])
        html, kind = self.env['ir.actions.report']._render_qweb_html('gt_ceramic_dispatch_control.action_ceramic_packing_list', shipment.ids)
        text = html.decode()
        self.assertIn('S02', text)
        self.assertIn('ACTUAL-S02', text)
        for confidential in ('CONFIDENTIAL-ACCEPTANCE-ONLY', 'PRIVATE-CUSTOMER-ACCEPTANCE', self.operator.login, 'planned_fingerprint', 'approval_fingerprint'):
            self.assertNotIn(confidential, text)
        self.product.name = 'Product renamed after completion'
        later, kind = self.env['ir.actions.report']._render_qweb_html('gt_ceramic_dispatch_control.action_ceramic_packing_list', shipment.ids)
        self.assertIn(shipment.line_ids.product_name, later.decode())
        self.assertNotIn('Product renamed after completion', later.decode())

    def test_immutable_snapshot_and_completed_stock(self):
        shipment = self.completed()
        for record, values in ((shipment, {'area_sqm': 999}), (shipment.line_ids, {'full_boxes': 999}),
                               (shipment.content_ids, {'shade': 'FAKE'}), (shipment.picking_id.move_line_ids, {'quantity': 4}),
                               (shipment.picking_id.move_ids, {'product_uom_qty': 4})):
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                record.write(values)
        for model in ('gt.ceramic.shipment', 'gt.ceramic.shipment.line', 'gt.ceramic.shipment.pallet', 'gt.ceramic.shipment.content'):
            with self.assertRaises(AccessError):
                self.env[model].create({})

    def test_packing_list_rejects_config_only_user_and_uncompleted(self):
        picking = self.prepared()
        with self.assertRaises(ValidationError):
            picking.action_ceramic_packing_list()
        shipment = self.completed()
        with self.assertRaises(AccessError):
            self.env['ir.actions.report'].with_user(self.manager)._render_qweb_html('gt_ceramic_dispatch_control.action_ceramic_packing_list', shipment.ids)

    def test_evidence_private_and_immutable(self):
        doc, request, evidence = self.approved_deviation()
        for user in (self.inspector, self.auditor, self.sales):
            with self.assertRaises(AccessError):
                evidence.with_user(user).read(['name', 'raw'])
        for values in ({'raw': b'changed'}, {'public': True}, {'access_token': 'public-token'}):
            with self.assertRaises(AccessError), self.env.cr.savepoint():
                evidence.write(values)

    def test_hard_shortage_never_eligible_for_concession(self):
        doc = self.ready(self.document(qty=1000, ordered=1000), boxes=249)
        self.assertFalse(doc.action_inspect())
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            doc.action_verify_for_concession()
        issue = doc.exception_ids.filtered(lambda r: r.code == 'QUANTITY_SHORTAGE')
        self.assertEqual(issue.severity, 'hard')
        with self.assertRaises(ValidationError):
            self.env['gt.ceramic.concession'].with_user(self.operator).create({'exception_id': issue.id})

    def test_readiness_counts_unprepared_and_buckets_reconcile(self):
        unprepared = self.prepared()
        waiting = self.ready().picking_id
        prepared = self.document().picking_id
        data = self.env['gt.ceramic.dispatch'].with_user(self.operator).get_management_dashboard()
        self.assertEqual(data['open_total'], 3)
        self.assertEqual(sum(row['count'] for row in data['cards']), 3)
        counts = {r['key']: r['count'] for r in data['cards']}
        self.assertEqual((counts['not_prepared'], counts['awaiting_inspection'], counts['preparing']), (1, 1, 1))
        for row in data['cards']:
            self.assertEqual(self.env[row['model']].with_user(self.operator).search_count(row['domain']), row['count'])

    def test_completed_partial_returns_preserve_gross_and_net(self):
        shipment = self.completed()
        first = self.returned(shipment.line_ids.move_id, qty=2)
        second = self.returned(shipment.line_ids.move_id, qty=2)
        shipment.invalidate_recordset()
        self.assertEqual(shipment.line_ids.returned_quantity, 4)
        self.assertEqual(shipment.line_ids.net_quantity, 4)
        self.assertEqual(shipment.full_boxes, 2)
        self.assertAlmostEqual(shipment.returned_area_sqm, 1.44)
        self.assertAlmostEqual(shipment.net_area_sqm, 1.44)
        data = self.env['gt.ceramic.dispatch'].with_user(self.operator).get_management_dashboard()
        totals = {r['key']: r['value'] for r in data['quantities']}
        self.assertEqual((totals['shipments'], totals['full_boxes'], totals['return_pieces']), (1, 2, 4))
        self.assertAlmostEqual(totals['net_area'], 1.44)

    def test_draft_cancelled_and_wrong_lot_returns_are_not_misallocated(self):
        shipment = self.completed()
        draft = shipment.line_ids.move_id.picking_id._create_return()
        self.assertEqual(shipment.line_ids.returned_quantity, 0)
        draft.action_cancel()
        self.assertEqual(shipment.line_ids.returned_quantity, 0)
        other_lot = self.make_lot(name='UNALLOCATED-RETURN')
        self.make_metadata(lot_id=other_lot.id)
        original_lot = self.lot
        self.lot = other_lot
        try:
            move = self.returned(shipment.line_ids.move_id, qty=2)
        finally:
            self.lot = original_lot
        row = self.env['gt.ceramic.return.analysis'].search([('move_id', '=', move.id)])
        self.assertEqual(row.allocation_state, 'unallocated')
        self.assertEqual(row.lot_id, other_lot)
        self.assertEqual(shipment.line_ids.returned_quantity, 0)
        self.assertTrue(shipment.line_ids.unallocated_returns)
        data = self.env['gt.ceramic.dispatch'].with_user(self.operator).get_management_dashboard()
        self.assertTrue(data['net_allocation_warning'])
        self.assertIsNone(next(r['value'] for r in data['quantities'] if r['key'] == 'net_area'))

    def test_approval_invalidates_on_quantity_change_and_refresh_is_pure(self):
        doc, request, evidence = self.approved_deviation()
        doc.picking_id.sudo().move_line_ids.quantity = 4
        self.assertEqual(request.state, 'invalidated')
        self.assertEqual(doc.picking_id._ceramic_readiness()['key'], 'stale')
        before = (self.env['gt.ceramic.exception'].search_count([]), self.env['gt.ceramic.concession'].search_count([]),
                  self.env['mail.activity'].search_count([]), self.env['stock.quant'].search([]).read(['quantity', 'reserved_quantity']))
        for _ in range(2):
            self.env['gt.ceramic.dispatch'].with_user(self.operator).get_management_dashboard()
        after = (self.env['gt.ceramic.exception'].search_count([]), self.env['gt.ceramic.concession'].search_count([]),
                 self.env['mail.activity'].search_count([]), self.env['stock.quant'].search([]).read(['quantity', 'reserved_quantity']))
        self.assertEqual(before, after)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            doc.picking_id.sudo()._action_done()

    def test_auditor_and_self_approver_have_no_completion_authority(self):
        doc = self.verified()
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            doc.picking_id.with_user(self.auditor)._action_done()
        doc, request, evidence = self.approved_deviation(approve=False)
        with self.assertRaises(AccessError):
            request.with_user(self.operator).action_approve()
        with self.assertRaises(AccessError):
            request.with_user(self.inspector).action_approve()
        with self.assertRaises(AccessError):
            request.with_user(self.auditor).action_approve()

    def test_no_lot_constraint_can_hide_behind_eligible_shade_error(self):
        alternative = self.make_lot(name='WRONG-EXPLICIT-LOT')
        shade = self.env['gt.ceramic.shade'].create({'company_id': self.company.id, 'name': 'Other shade', 'code': 'WRONG-S'})
        self.make_metadata(lot_id=alternative.id, shade_id=shade.id)
        doc = self.ready(self.document(lot=alternative, ceramic_policy='specific_lot',
            ceramic_lot_id=self.lot.id, ceramic_shade_id=self.shade.id))
        self.assertFalse(doc.action_inspect())
        self.assertIn('REQUIRED_LOT_MISMATCH', doc.exception_ids.mapped('code'))
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            doc.action_verify_for_concession()
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            doc.picking_id.sudo()._action_done()

    def test_loose_pieces_are_separate_and_unpalletized_is_not_a_pallet(self):
        shipment = self.completed(qty=9)
        self.assertEqual((shipment.full_boxes, shipment.loose_pieces, shipment.total_pieces), (2, 1, 9))
        self.assertEqual((shipment.actual_pallets, shipment.unpalletized_boxes), (0, 2))
        self.assertFalse(shipment.pallet_ids)
        self.assertFalse(shipment.content_ids.pallet_id)
        self.assertAlmostEqual(shipment.area_sqm, 3.24)
        html, kind = self.env['ir.actions.report']._render_qweb_html('gt_ceramic_dispatch_control.action_ceramic_packing_list', shipment.ids)
        self.assertIn('Unpalletized stock', html.decode())
        self.assertIn('Loose pieces', html.decode())

    def test_real_100_box_manifest_example_and_pallet_reuse(self):
        product = self.env['product.product'].create({'name': 'Example 1200 x 600 tile', 'tracking': 'lot', 'is_storable': True})
        self.make_profile(product_id=product.id, pieces_per_box=2, printed_coverage=1.44)
        lot = self.make_lot(product_id=product.id, name='EXAMPLE-BATCH')
        self.make_metadata(lot_id=lot.id)
        self.add_stock(product=product, lot=lot, quantity=200)
        doc = self.document(qty=200, ordered=200, product=product, lot=lot)
        for identifier, boxes in [('P001', 40), ('P002', 35), ('P003', 20)]:
            self.observe(doc, boxes=boxes, pallet_id=self.pallet(doc, identifier).id)
        self.observe(doc, boxes=5)
        doc.action_submit()
        for observation in doc.observation_ids:
            self.recount(observation)
        doc.checklist_ids.with_user(self.inspector).write({'result': 'pass'})
        self.assertTrue(doc.with_user(self.inspector).action_verify())
        doc.picking_id.sudo()._action_done()
        shipment = self.env['gt.ceramic.shipment'].search([('picking_id', '=', doc.picking_id.id)])
        self.assertEqual((shipment.full_boxes, shipment.total_pieces, shipment.actual_pallets, shipment.unpalletized_boxes), (100, 200, 3, 5))
        self.assertAlmostEqual(shipment.area_sqm, 144)
        self.assertEqual(sum(shipment.content_ids.mapped('full_boxes')), 100)
        before = shipment.pallet_ids.read(['identifier', 'package_name'])
        reused = self.completed(pallet=True)
        self.assertEqual(shipment.pallet_ids.read(['identifier', 'package_name']), before)
        first = self.completed(pallet=True)
        data = self.env['gt.ceramic.dispatch'].with_user(self.operator).get_management_dashboard()
        self.assertEqual(next(r['value'] for r in data['quantities'] if r['key'] == 'pallets'), 5)
        self.assertEqual(reused.pallet_ids.identifier, first.pallet_ids.identifier)

    def test_backorders_are_separate_verified_completed_shipments(self):
        self.add_stock(quantity=16)
        first = self.verified(doc=self.document(qty=8, ordered=16))
        first.picking_id.sudo()._action_done()
        backorder = self.env['stock.picking'].search([('backorder_id', '=', first.picking_id.id)])
        self.assertEqual(len(backorder), 1)
        self.assertFalse(backorder.ceramic_dispatch_ids)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            backorder._action_done()
        backorder.action_assign()
        backorder.move_ids.picked = True
        self.verify_stock_picking(backorder)
        backorder._action_done()
        shipments = self.env['gt.ceramic.shipment'].search([])
        self.assertEqual(len(shipments), 2)
        self.assertEqual(sum(shipments.mapped('total_pieces')), 16)
        self.assertEqual(len(shipments.dispatch_id), 2)

    def test_stock_failure_rolls_back_snapshot_and_concession_consumption(self):
        doc, request, evidence = self.approved_deviation()
        model = type(self.env['gt.ceramic.shipment'])
        with patch.object(model, '_complete', side_effect=ValidationError('Injected snapshot persistence failure')):
            with self.assertRaises(ValidationError):
                doc.picking_id.sudo()._action_done()
        self.env.invalidate_all()
        self.assertNotEqual(doc.picking_id.state, 'done')
        self.assertEqual(request.state, 'approved')
        self.assertFalse(self.env['gt.ceramic.shipment'].search([]))

    def test_concession_decision_durations_pending_population_and_history(self):
        doc, request, evidence = self.approved_deviation(approve=False)
        self.assertFalse(request.decision)
        data = self.env['gt.ceramic.dispatch'].with_user(self.operator).get_management_dashboard()
        self.assertEqual(data['decided_requests'], 0)
        self.assertIsNone(data['approval_rate'])
        self.assertIsNone(data['decision_hours'])
        request.with_user(self.dispatch_manager).action_approve()
        data = self.env['gt.ceramic.dispatch'].with_user(self.operator).get_management_dashboard()
        self.assertEqual(data['approval_rate'], 100)
        self.assertEqual(data['decided_requests'], 1)
        self.assertGreaterEqual(data['decision_hours'], 0)
        self.assertEqual(data['mismatch_history'], 1)
        self.assertEqual(data['affected_deliveries'], 1)
        with self.assertRaises(AccessError):
            request.with_user(self.dispatch_manager).write({'decision_notes': 'Cannot rewrite approval history'})

    def test_unauthorized_direct_pdf_export_and_report_id_filters(self):
        shipment = self.completed()
        report = self.env['ir.actions.report'].with_user(self.manager)
        with self.assertRaises(AccessError):
            report._render_qweb_pdf('gt_ceramic_dispatch_control.action_ceramic_packing_list', shipment.ids)
        self.sales.write({'group_ids': [Command.unlink(self.env.ref('stock.group_stock_user').id),
                                       Command.link(self.env.ref('base.group_allow_export').id)]})
        for operation in (lambda: shipment.with_user(self.sales).export_data(['name', 'full_boxes']),
                          lambda: self.env['gt.ceramic.dispatch'].with_user(self.sales).get_management_dashboard({'shipment_id': shipment.id})):
            with self.assertRaises(AccessError):
                operation()
        shipment.sale_ids.sudo().user_id = self.sales
        self.assertEqual(shipment.with_user(self.sales).export_data(['name', 'full_boxes'])['datas'][0][1], 2)
        with self.assertRaises(AccessError):
            shipment.with_user(self.sales).export_data(['internal_payload'])
        for identifiers in ([], [True], [2147483647]):
            with self.assertRaises(AccessError):
                self.env['report.gt_ceramic_dispatch_control.packing_list']._get_report_values(identifiers)

    def test_historical_fields_survive_permitted_config_and_display_changes(self):
        shipment = self.completed(pallet=True)
        values = shipment.read(['full_boxes', 'total_pieces', 'area_sqm', 'actual_pallets'])
        material = shipment.line_ids.read(['shade', 'calibre', 'batch', 'product_name', 'coverage_per_box'])
        self.product.name = 'Renamed tile after shipment'
        self.shade.active = False
        self.company.ceramic_display_area_unit = 'ft2'
        html, kind = self.env['ir.actions.report']._render_qweb_html('gt_ceramic_dispatch_control.action_ceramic_packing_list', shipment.ids)
        self.assertIn('ft2', html.decode())
        self.assertEqual(shipment.read(['full_boxes', 'total_pieces', 'area_sqm', 'actual_pallets']), values)
        self.assertEqual(shipment.line_ids.read(['shade', 'calibre', 'batch', 'product_name', 'coverage_per_box']), material)

    def test_repeat_order_requires_explicit_basis_for_prior_deviation(self):
        doc, request, evidence = self.approved_deviation()
        doc.picking_id.sudo()._action_done()
        order = self.env['sale.order'].create({'partner_id': self.partner.id, 'company_id': self.company.id})
        line = self.env['sale.order.line'].create({'order_id': order.id, 'product_id': self.product.id, 'product_uom_qty': 8})
        wizard = self.env['gt.ceramic.planning'].create({'sale_line_id': line.id, 'mode': 'history'})
        wizard.action_refresh()
        wizard.selected_row_id = wizard.row_ids.filtered(lambda r: r.history_line_id.picking_id == doc.picking_id)[:1]
        self.assertEqual(wizard.selected_row_id.details['metadata_reliability'], 'IMMUTABLE_COMPLETED_SHIPMENT_SNAPSHOT')
        with self.assertRaises(ValidationError):
            wizard.action_copy_history()
        wizard.history_basis = 'requirement'
        wizard.action_copy_history()
        self.assertEqual(line.ceramic_shade_id, self.shade)
        self.assertNotEqual(line.ceramic_shade_id.code, 'S02')

    def test_management_filters_dates_trends_and_empty_state(self):
        shipment = self.completed()
        today = fields.Date.context_today(self.operator)
        service = self.env['gt.ceramic.dispatch'].with_user(self.operator)
        for grain in ('day', 'week', 'month'):
            for measure in ('shipments', 'full_boxes', 'total_pieces', 'area_sqm', 'actual_pallets'):
                data = service.get_management_dashboard({'date_from': str(today - timedelta(days=3)), 'date_to': str(today)}, grain=grain, trend_metric=measure)
                self.assertTrue(data['trend']['rows'])
                self.assertEqual(data['trend']['unit'], {'shipments': 'shipments', 'full_boxes': 'boxes', 'total_pieces': 'pieces', 'area_sqm': 'm2', 'actual_pallets': 'pallet movements'}[measure])
        data = service.get_management_dashboard({'date_from': '2000-01-01', 'date_to': '2000-01-03'}, grain='day')
        self.assertEqual(len(data['trend']['rows']), 3)
        self.assertTrue(all(r['value'] == 0 for r in data['trend']['rows']))
        self.assertFalse(data['recent'])
        self.assertEqual(next(r['value'] for r in data['quantities'] if r['key'] == 'shipments'), 0)
        json.dumps(service.get_management_dashboard(), default=str)

    def test_search_filters_validate_source_and_support_full_choice_search(self):
        service = self.env['gt.ceramic.dispatch'].with_user(self.operator)
        for key in ('product_id', 'shade_id', 'calibre_id', 'warehouse_id'):
            self.assertIsInstance(service.search_management_filter_options(key, '', self.company.ids), list)
        for filters in ({'severity': 'fake'}, {'concession_state': 'fake'}, {'dispatch_status': 'fake'}, {'shipment_id': True}, {'unknown': 1}):
            with self.assertRaises((ValidationError, AccessError)):
                service.get_management_dashboard(filters)
        with self.assertRaises(AccessError):
            service.get_management_dashboard({'company_ids': self.other_company.ids})

    def test_live_dashboard_is_bounded_and_performance_is_measured(self):
        for _ in range(30):
            self.ready()
        self.env.flush_all()
        service = self.env['gt.ceramic.dispatch'].with_user(self.operator)
        started, queries = time.perf_counter(), self.env.cr.sql_log_count
        data = service.get_management_dashboard()
        elapsed, count = time.perf_counter() - started, self.env.cr.sql_log_count - queries
        self.assertEqual(data['open_total'], 30)
        self.assertEqual(len(data['attention']), 20)
        self.assertTrue(data['has_more'])
        self.assertEqual(len(service.get_management_dashboard(offset=20)['attention']), 10)
        self.assertFalse(any('id' in row for row in data['cards']))
        logging.getLogger(__name__).info('P5 COMPLETE performance: 30 submitted deliveries; 20-row attention page; %.3f seconds; %s SQL queries; warm fixture transaction', elapsed, count)
