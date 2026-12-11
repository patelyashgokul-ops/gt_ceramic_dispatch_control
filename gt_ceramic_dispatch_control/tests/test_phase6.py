# Copyright 2026 Golok Technology. License OPL-1.
"""Release regressions for transaction boundaries and customer deviations."""
from unittest.mock import patch
from lxml import etree

from odoo import Command
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import tagged
from .test_phase5_complete import TestPhase5Complete
from .common import CeramicCase
from .test_phase3 import TestPhase3


@tagged('post_install', '-at_install')
class TestPhase6(CeramicCase):
    prepared = TestPhase3.prepared
    document = TestPhase3.document
    observe = TestPhase3.observe
    recount = TestPhase3.recount
    ready = TestPhase3.ready
    approved_deviation = TestPhase5Complete.approved_deviation

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'Release regression customer'})
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1)
        for user in (cls.operator, cls.inspector, cls.dispatch_manager):
            user.write({'group_ids': [Command.link(cls.env.ref('stock.group_stock_user').id)]})

    def setUp(self):
        super().setUp()
        self.metadata = self.make_metadata()

    def test_additive_roles_keep_required_form_actions(self):
        view = self.env['gt.ceramic.dispatch'].with_user(self.inspector).get_view(view_type='form')
        buttons = etree.fromstring(view['arch']).xpath('//button/@name')
        self.assertIn('action_verify', buttons)
        self.assertIn('action_verify_for_concession', buttons)
        self.assertNotIn('action_start', buttons)
        view = self.env['gt.ceramic.concession'].with_user(self.dispatch_manager).get_view(view_type='form')
        buttons = etree.fromstring(view['arch']).xpath('//button/@name')
        self.assertIn('action_approve', buttons)
        self.assertIn('action_reject', buttons)
        with self.assertRaises(AccessError):
            self.env['gt.ceramic.dispatch'].with_user(self.auditor).get_view(view_type='form')
        self.auditor.write({'group_ids': [Command.link(self.env.ref('stock.group_stock_user').id)]})
        view = self.env['gt.ceramic.dispatch'].with_user(self.auditor).get_view(view_type='form')
        buttons = etree.fromstring(view['arch']).xpath('//button/@name')
        self.assertNotIn('action_verify', buttons)
        self.assertNotIn('action_start', buttons)
        self.assertFalse(self.inspector.has_group('stock.group_stock_manager'))

    def test_consumption_failure_rolls_back_completed_stock_and_snapshot(self):
        doc, request, _ = self.approved_deviation()
        before = self.env['stock.quant'].search([('product_id', '=', self.product.id)]).mapped('quantity')
        original = type(request)._consume
        def consume_then_fail(records):
            original(records)
            raise ValidationError('Injected failure after concession consumption')
        with patch.object(type(request), '_consume', consume_then_fail):
            with self.assertRaises(ValidationError):
                doc.picking_id.sudo()._action_done()
        self.env.invalidate_all()
        self.assertNotEqual(doc.picking_id.state, 'done')
        self.assertEqual(request.state, 'approved')
        self.assertEqual(request.exception_id.state, 'open')
        self.assertFalse(self.env['gt.ceramic.shipment'].search([]))
        self.assertEqual(self.env['stock.quant'].search([('product_id', '=', self.product.id)]).mapped('quantity'), before)

    def test_failure_after_snapshot_creation_rolls_back_all_frozen_rows(self):
        doc, request, _ = self.approved_deviation()
        model = type(self.env['gt.ceramic.shipment'])
        original = model._complete
        def create_then_fail(records, picking, dispatch, capture):
            original(records, picking, dispatch, capture)
            raise ValidationError('Injected failure after snapshot persistence')
        with patch.object(model, '_complete', create_then_fail):
            with self.assertRaises(ValidationError):
                doc.picking_id.sudo()._action_done()
        self.env.invalidate_all()
        self.assertNotEqual(doc.picking_id.state, 'done')
        self.assertEqual(request.state, 'approved')
        for model in ('gt.ceramic.shipment', 'gt.ceramic.shipment.line', 'gt.ceramic.shipment.content', 'gt.ceramic.shipment.pallet'):
            self.assertFalse(self.env[model].search([]), model)

    def test_post_completion_quantity_reconciliation_rolls_back(self):
        doc, request, _ = self.approved_deviation()
        model = type(self.env['gt.ceramic.shipment'])
        original = model._capture
        def corrupted(records, picking, dispatch):
            capture = original(records, picking, dispatch)
            capture['lines'][0]['quantity'] += 1
            return capture
        with patch.object(model, '_capture', corrupted):
            with self.assertRaises(ValidationError):
                doc.picking_id.sudo()._action_done()
        self.env.invalidate_all()
        self.assertNotEqual(doc.picking_id.state, 'done')
        self.assertEqual(request.state, 'approved')
        self.assertFalse(self.env['gt.ceramic.shipment'].search([]))

    def test_post_completion_lot_reconciliation_rolls_back(self):
        doc, request, _ = self.approved_deviation()
        model = type(self.env['gt.ceramic.shipment'])
        original = model._capture
        def corrupted(records, picking, dispatch):
            capture = original(records, picking, dispatch)
            capture['lines'][0]['lot_id'] = self.lot.id
            return capture
        with patch.object(model, '_capture', corrupted):
            with self.assertRaises(ValidationError):
                doc.picking_id.sudo()._action_done()
        self.env.invalidate_all()
        self.assertNotEqual(doc.picking_id.state, 'done')
        self.assertEqual(request.state, 'approved')
        self.assertFalse(self.env['gt.ceramic.shipment'].search([]))

    def test_calibre_concession_records_actual_and_preserves_requirement(self):
        calibre = self.env['gt.ceramic.calibre'].create({'company_id': self.company.id, 'name': 'Actual C02', 'code': 'C02'})
        lot = self.make_lot(name='ACTUAL-C02')
        self.make_metadata(lot_id=lot.id, calibre_id=calibre.id)
        self.add_stock(lot=lot, quantity=8)
        doc = self.ready(self.document(lot=lot, ceramic_calibre_id=self.calibre.id))
        self.assertTrue(doc.action_verify_for_concession())
        issue = doc.exception_ids.filtered(lambda row: row.severity == 'concession')
        self.assertEqual(len(issue), 1)
        request = self.env['gt.ceramic.concession'].with_user(self.operator).create({
            'exception_id': issue.id, 'manager_id': self.dispatch_manager.id, 'reason': 'Test customer acceptance of calibre.'})
        self.env['ir.attachment'].with_user(self.operator).create({'name': 'TEST-ACCEPTANCE.txt', 'raw': b'Fictional customer acceptance',
            'res_model': request._name, 'res_id': request.id, 'company_id': self.company.id})
        request.action_submit()
        request.with_user(self.dispatch_manager).action_approve()
        self.assertEqual(doc.picking_id._ceramic_readiness()['key'], 'ready_concession')
        doc.picking_id.sudo()._action_done()
        shipment = self.env['gt.ceramic.shipment'].search([('picking_id', '=', doc.picking_id.id)])
        self.assertEqual(shipment.line_ids.calibre, 'C02')
        self.assertEqual(shipment.line_ids.requirement_id.ceramic_calibre_id, self.calibre)
        self.assertEqual(request.state, 'consumed')

    def test_new_observations_exclude_inspector_defaults_from_form_payload(self):
        """Both x2many occurrences participate in the new record save payload."""
        view = self.env['gt.ceramic.dispatch'].with_user(self.operator).get_view(view_type='form')
        arch = etree.fromstring(view['arch'])
        for name in ('inspector_boxes', 'inspector_loose'):
            fields = arch.xpath('//field[@name="observation_ids"]/list/field[@name="%s"]' % name)
            self.assertTrue(fields)
            self.assertTrue(all(field.get('readonly') == 'not id' for field in fields))
        doc = self.document()
        self.assertTrue(doc.line_ids.display_name)
        match = self.env['gt.ceramic.dispatch.line'].with_user(self.operator).name_search(doc.line_ids.lot_id.name)
        self.assertIn(doc.line_ids.id, [identifier for identifier, label in match])
        obs = self.observe(doc, boxes=2)
        self.assertEqual(obs.quantity, 2 * self.profile.pieces_per_box)
        self.assertFalse(obs.reviewed_by)
        with self.assertRaises(AccessError), self.env.cr.savepoint():
            self.env['gt.ceramic.dispatch.observation'].with_user(self.operator).create({
                'dispatch_id': doc.id, 'line_id': doc.line_ids.id, 'product_id': self.product.id,
                'lot_id': self.lot.id, 'boxes': 2, 'inspector_boxes': 0})

    def test_planning_selection_searches_stored_material_references(self):
        doc = self.document()
        wizard = self.env['gt.ceramic.planning'].create({
            'sale_line_id': doc.line_ids.requirement_id.sale_line_id.id, 'mode': 'availability'})
        row = self.env['gt.ceramic.planning.row'].create({
            'wizard_id': wizard.id, 'lot_id': self.lot.id, 'shade_id': self.shade.id,
            'calibre_id': self.calibre.id, 'reason_code': 'MATCH'})
        for term in (self.lot.name, self.shade.code, self.calibre.code):
            self.assertIn(row.id, [identifier for identifier, label in row.name_search(term)])
