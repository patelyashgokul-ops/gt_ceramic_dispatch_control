# Copyright 2026 Golok Technology. License OPL-1.
import json
from datetime import timedelta
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from .common import CeramicCase
from .test_phase3 import TestPhase3


@tagged('post_install', '-at_install')
class TestPhase5Complete(CeramicCase):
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
