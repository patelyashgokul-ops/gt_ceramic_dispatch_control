# Copyright 2026 Golok Technology. License OPL-1.
import json
import time
from unittest.mock import patch
from psycopg2 import IntegrityError
from odoo import Command
from odoo.exceptions import AccessError, ValidationError, UserError
from odoo.tests import tagged
from odoo.tools import mute_logger
from .common import CeramicCase


@tagged('post_install', '-at_install')
class TestPhase3(CeramicCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'Phase 3 Customer'})
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1)
        for user in (cls.operator, cls.inspector, cls.dispatch_manager, cls.auditor, cls.sales):
            user.write({'group_ids': [Command.link(cls.env.ref('stock.group_stock_user').id)]})

    def setUp(self):
        super().setUp()
        self.metadata = self.make_metadata()

    def reject(self, fn, exception=(AccessError, ValidationError, UserError, IntegrityError)):
        with self.assertRaises(exception), self.env.cr.savepoint():
            fn()

    def prepared(self, qty=8, ordered=8, product=None, lot=None, **requirement):
        product, lot = product or self.product, lot or self.lot
        order = self.env['sale.order'].create({'partner_id': self.partner.id, 'company_id': self.company.id, 'warehouse_id': self.warehouse.id})
        vals = {'order_id': order.id, 'product_id': product.id, 'product_uom_qty': ordered, 'ceramic_loose_allowed': True}
        vals.update(requirement)
        line = self.env['sale.order.line'].create(vals)
        order.action_confirm()
        move = line.move_ids.filtered(lambda m: m.location_dest_id.usage == 'customer')[:1]
        move._do_unreserve()
        self.env['stock.move.line'].create({'picking_id': move.picking_id.id, 'move_id': move.id,
            'product_id': product.id, 'lot_id': lot.id, 'quantity': qty, 'uom_id': product.uom_id.id,
            'location_id': move.location_id.id, 'location_dest_id': move.location_dest_id.id, 'picked': True})
        return move.picking_id

    def document(self, picking=None, **kwargs):
        picking = picking or self.prepared(**kwargs)
        action = picking.with_user(self.operator).action_ceramic_prepare()
        doc = self.env['gt.ceramic.dispatch'].browse(action['res_id']).with_user(self.operator)
        doc.write({'inspector_id': self.inspector.id})
        doc.action_start()
        return doc

    def observe(self, doc, **overrides):
        line = doc.line_ids[:1]
        vals = {'dispatch_id': doc.id, 'line_id': line.id, 'product_id': line.product_id.id, 'lot_id': line.lot_id.id,
                'shade': line.shade, 'calibre': line.calibre, 'batch': line.batch, 'boxes': line.boxes, 'loose': line.loose}
        vals.update(overrides)
        return self.env['gt.ceramic.dispatch.observation'].with_user(self.operator).create(vals)

    def pallet(self, doc, identifier='  0001-a  ', **kwargs):
        return self.env['gt.ceramic.dispatch.pallet'].with_user(self.operator).create(dict(dispatch_id=doc.id, identifier=identifier, **kwargs))

    def recount(self, obs, **overrides):
        vals = {'inspector_boxes': obs.boxes, 'inspector_loose': obs.loose, 'inspector_shade': obs.shade,
                'inspector_calibre': obs.calibre, 'inspector_batch': obs.batch, 'inspector_product_id': obs.product_id.id,
                'inspector_lot_id': obs.lot_id.id, 'confirm_recount': True}
        vals.update(overrides)
        return obs.with_user(self.inspector).write(vals)

    def ready(self, doc=None, **obs_values):
        doc = doc or self.document()
        obs = self.observe(doc, **obs_values)
        self.assertTrue(doc.action_submit())
        self.recount(obs)
        doc.checklist_ids.with_user(self.inspector).write({'result': 'pass'})
        return doc.with_user(self.inspector)

    def verified(self, **kwargs):
        doc = self.ready(**kwargs)
        self.assertTrue(doc.action_verify(), doc.results)
        self.assertEqual(doc.state, 'verified')
        return doc

    def codes(self, doc):
        return {r['code'] for r in self.env['gt.ceramic.reconciliation']._reconcile(doc)}

    def second_lot(self):
        lot = self.make_lot(name='SECOND')
        self.make_metadata(lot_id=lot.id)
        return lot

    def test_p3_t01_prepare(self):
        doc = self.document()
        self.assertEqual((doc.revision, doc.state, doc.company_id), (1, 'preparing', self.company))
        self.assertTrue(doc.name.startswith('CD/'))

    def test_p3_t02_idempotent(self):
        doc = self.document()
        self.assertEqual(doc.picking_id.with_user(self.operator).action_ceramic_prepare()['res_id'], doc.id)
        self.assertEqual(len(doc.picking_id.ceramic_dispatch_ids), 1)

    def test_p3_t03_ordinary(self):
        p = self.env['product.product'].create({'name': 'Ordinary', 'is_storable': True})
        picking = self.prepared(product=p, lot=self.make_lot(product_id=p.id))
        self.reject(lambda: self.document(picking))
        self.assertFalse(picking.ceramic_dispatch_ids)

    def test_p3_t04_receipt(self):
        picking = self.prepared()
        picking.picking_type_id = self.warehouse.in_type_id
        self.reject(lambda: self.document(picking))

    def test_p3_t05_return(self):
        picking = self.prepared()
        picking.location_id = self.env.ref('stock.stock_location_customers')
        self.reject(lambda: self.document(picking))

    def test_p3_t06_cancelled(self):
        picking = self.prepared()
        picking.action_cancel()
        self.reject(lambda: self.document(picking))

    def test_p3_t07_missing_requirement(self):
        picking = self.prepared()
        from ..models.stock_requirement import StockMove
        super(StockMove, picking.move_ids).write({'ceramic_requirement_id': False})
        self.reject(lambda: self.document(picking))

    def test_p3_t08_execution_quantity(self):
        doc = self.document(qty=4, ordered=8)
        self.assertEqual((doc.line_ids.quantity, doc.line_ids.boxes), (4, 1))
        self.assertEqual(doc.line_ids.requirement_id.sale_line_id.product_uom_qty, 8)

    def test_p3_t09_reservations(self):
        picking = self.prepared()
        picking.move_line_ids.picked = False
        self.reject(lambda: self.document(picking))
        picking.move_line_ids.picked = True
        doc = self.document(picking)
        self.assertFalse(doc.observation_ids)
        self.assertEqual(doc.totals['boxes'], 0)

    def test_p3_t10_protected_expected(self):
        doc = self.document()
        self.reject(lambda: doc.line_ids.write({'quantity': 999}))
        self.assertEqual(doc.line_ids.quantity, 8)

    def test_p3_t11_observation(self):
        doc = self.document()
        obs = self.observe(doc)
        self.assertEqual((obs.quantity, obs.recorded_by), (8, self.operator))
        self.assertTrue(obs.recorded_at)

    def test_p3_t12_unexpected_product(self):
        doc = self.document()
        product = self.env['product.product'].create({'name': 'Unexpected'})
        obs = self.observe(doc, line_id=False, product_id=product.id, lot_id=False)
        self.assertEqual(obs.quantity, 0)
        self.assertIn('UNEXPECTED_PRODUCT', self.codes(doc))

    def test_p3_t13_unexpected_lot(self):
        doc = self.document()
        self.observe(doc, lot_id=self.second_lot().id)
        self.assertIn('UNEXPECTED_LOT', self.codes(doc))

    def test_p3_t14_unknown_shade(self):
        doc = self.document()
        obs = self.observe(doc, shade='000-UNKNOWN')
        self.assertEqual(obs.shade, '000-UNKNOWN')
        self.assertIn('OBSERVED_SHADE_MISMATCH', self.codes(doc))

    def test_p3_t15_unknown_calibre(self):
        doc = self.document()
        obs = self.observe(doc, calibre='CODE-X')
        self.assertEqual(obs.calibre, 'CODE-X')
        self.assertIn('OBSERVED_CALIBRE_MISMATCH', self.codes(doc))

    def test_p3_t16_full_boxes(self):
        doc = self.document()
        obs = self.observe(doc)
        self.assertEqual((obs.boxes, obs.total_pieces, obs.quantity), (2, 8, 8))

    def test_p3_t17_loose(self):
        doc = self.document(qty=7)
        obs = self.observe(doc)
        self.assertEqual((obs.boxes, obs.loose, obs.quantity), (1, 3, 7))

    def test_p3_t18_loose_prohibited(self):
        doc = self.document(ceramic_loose_allowed=False)
        self.reject(lambda: self.observe(doc, loose=1))

    def test_p3_t19_fractional(self):
        doc = self.document()
        for field in ('boxes', 'loose'):
            self.reject(lambda: self.observe(doc, **{field: '1.00000000000000001'}))

    def test_p3_t20_nonfinite(self):
        doc = self.document()
        for value in (-1, float('nan'), float('inf')):
            self.reject(lambda: self.observe(doc, boxes=value))

    def test_p3_t21_confirmed_area(self):
        doc = self.document()
        obs = self.observe(doc)
        self.assertAlmostEqual(obs.area_sqm, 2.88)
        self.assertEqual(obs.packaging_snapshot, doc.line_ids.requirement_id.snapshot)

    def test_p3_t22_manual_pallet(self):
        pallet = self.pallet(self.document())
        self.assertEqual(pallet.identifier, '0001-A')
        self.assertFalse(pallet.package_id)

    def test_p3_t23_standard_package(self):
        picking = self.prepared()
        package = self.env['stock.package'].create({'name': 'PKG-1'})
        picking.move_line_ids.result_package_id = package
        doc = self.document(picking)
        pallet = self.pallet(doc, package_id=package.id)
        self.assertEqual(pallet.package_id, package)
        self.observe(doc, pallet_id=pallet.id)
        self.assertNotIn('PALLET_CONTENT_MISMATCH', self.codes(doc))

    def test_p3_t24_duplicate_pallet(self):
        doc = self.document()
        self.pallet(doc)
        self.reject(lambda: self.pallet(doc, '0001-A'))
        self.assertEqual(len(doc.pallet_ids), 1)

    def test_p3_t25_duplicate_package(self):
        picking = self.prepared()
        package = self.env['stock.package'].create({'name': 'PKG-1'})
        picking.move_line_ids.result_package_id = package
        doc = self.document(picking)
        self.pallet(doc, package_id=package.id)
        self.reject(lambda: self.pallet(doc, 'SECOND', package_id=package.id))

    def test_p3_t26_active_claim(self):
        doc1, doc2 = self.document(), self.document()
        self.pallet(doc1)
        self.reject(lambda: self.pallet(doc2))
        self.assertFalse(doc2.pallet_ids)

    def test_p3_t27_package_company(self):
        package = self.env['stock.package'].create({'name': 'COMPANY-B'})
        self.env['stock.quant']._update_available_quantity(self.product,
            self.env['stock.location'].create({'name': 'Company B Stock', 'usage': 'internal', 'company_id': self.other_company.id}),
            8, lot_id=self.make_lot(company_id=self.other_company.id), package_id=package)
        self.reject(lambda: self.pallet(self.document(), package_id=package.id))

    def test_p3_t28_actual_count(self):
        doc = self.document()
        for name in ('A', 'B', 'C'):
            self.pallet(doc, name)
        self.assertEqual(doc.actual_pallet_count, 3)

    def test_p3_t29_estimate_independent(self):
        doc = self.document()
        self.pallet(doc, 'A')
        self.pallet(doc, 'B')
        self.assertEqual((doc.actual_pallet_count, doc.totals['estimated_pallets']), (2, 1))

    def test_p3_t30_unpalletized(self):
        doc = self.document()
        self.observe(doc)
        self.assertEqual((doc.totals['unpalletized_boxes'], doc.actual_pallet_count), (2, 0))
        doc.require_pallets = True
        self.assertIn('REQUIRED_PALLET_MISSING', self.codes(doc))

    def test_p3_t31_partial_pallet(self):
        doc = self.document()
        self.observe(doc, pallet_id=self.pallet(doc).id)
        self.assertNotIn('PALLET_CAPACITY_EXCEEDED', self.codes(doc))

    def test_p3_t32_capacity(self):
        doc = self.document(qty=164, ordered=164)
        self.observe(doc, pallet_id=self.pallet(doc).id)
        self.assertIn('PALLET_CAPACITY_EXCEEDED', self.codes(doc))

    def test_p3_t33_multi_lot_pallet(self):
        picking = self.prepared()
        first = picking.move_line_ids
        first.quantity = 4
        first.copy({'quantity': 4, 'lot_id': self.second_lot().id, 'picked': True})
        doc = self.document(picking)
        pallet = self.pallet(doc)
        for line in doc.line_ids:
            self.observe(doc, line_id=line.id, lot_id=line.lot_id.id, boxes=line.boxes, pallet_id=pallet.id)
        self.assertEqual(pallet.contents['lots'], 2)
        self.assertNotIn('QUANTITY_SHORTAGE', self.codes(doc))

    def test_p3_t34_wrong_product(self):
        self.test_p3_t12_unexpected_product()

    def test_p3_t35_wrong_lot(self):
        self.test_p3_t13_unexpected_lot()

    def test_p3_t36_wrong_shade(self):
        doc = self.ready(shade='S02')
        self.assertFalse(doc.action_verify())
        self.assertEqual(doc.state, 'discrepancy_found')

    def test_p3_t37_wrong_calibre(self):
        doc = self.ready(calibre='WRONG')
        self.assertFalse(doc.action_verify())
        self.assertIn('OBSERVED_CALIBRE_MISMATCH', {r['code'] for r in doc.results})

    def test_p3_t38_wrong_batch(self):
        doc = self.document()
        self.observe(doc, batch='OTHER')
        self.assertIn('OBSERVED_BATCH_MISMATCH', self.codes(doc))

    def test_p3_t39_shortage(self):
        doc = self.document(qty=2000, ordered=2000)
        self.observe(doc, boxes=495)
        result = next(r for r in self.env['gt.ceramic.reconciliation']._reconcile(doc) if r['code'] == 'QUANTITY_SHORTAGE')
        self.assertEqual(result['difference'], -20)
        self.assertEqual(doc.picking_id.move_line_ids.quantity, 2000)

    def test_p3_t40_overage(self):
        doc = self.document()
        self.observe(doc, boxes=3)
        self.assertIn('QUANTITY_OVERAGE', self.codes(doc))

    def test_p3_t41_offsetting_lots(self):
        picking = self.prepared(qty=4, ordered=8)
        picking.move_line_ids.copy({'quantity': 4, 'lot_id': self.second_lot().id, 'picked': True})
        doc = self.document(picking)
        for index, line in enumerate(doc.line_ids.sorted('id')):
            self.observe(doc, line_id=line.id, lot_id=line.lot_id.id, boxes=2 if index else 0)
        self.assertEqual(doc.totals['pieces'], 8)
        self.assertTrue({'QUANTITY_SHORTAGE', 'QUANTITY_OVERAGE'} <= self.codes(doc))

    def test_p3_t42_inspector_difference(self):
        doc = self.document()
        obs = self.observe(doc)
        doc.action_submit()
        self.recount(obs, inspector_boxes=1)
        self.assertEqual(obs.boxes, 2)
        self.assertIn('OPERATOR_INSPECTOR_DIFFERENCE', self.codes(doc))

    def test_p3_t43_incomplete_checklist(self):
        doc = self.document()
        self.observe(doc)
        doc.action_submit()
        self.assertFalse(doc.with_user(self.inspector).action_verify())
        self.assertIn('CHECKLIST_INCOMPLETE', {r['code'] for r in doc.results})

    def test_p3_t44_failed_checklist(self):
        doc = self.document()
        self.observe(doc)
        doc.action_submit()
        doc.checklist_ids[:1].with_user(self.inspector).write({'result': 'fail', 'reason': 'Wrong design'})
        self.assertIn('CHECKLIST_FAILED', self.codes(doc))

    def test_p3_t45_invalid_na(self):
        doc = self.document()
        self.observe(doc)
        doc.action_submit()
        self.reject(lambda: doc.checklist_ids.filtered(lambda c: c.code == 'product').with_user(self.inspector).write({'result': 'na', 'reason': 'Skip'}))

    def test_p3_t46_independent_success(self):
        doc = self.verified()
        self.assertEqual(doc.verified_by, self.inspector)
        self.assertEqual(doc.snapshot_ids.payload['physical']['observations'][0]['boxes'], 2)

    def test_p3_t47_no_self_inspection(self):
        doc = self.document()
        self.operator.write({'group_ids': [Command.link(self.env.ref('gt_ceramic_dispatch_control.group_dispatch_inspector').id)]})
        doc.inspector_id = self.operator
        self.observe(doc)
        self.reject(lambda: doc.action_submit())
        self.reject(lambda: doc.action_verify())

    def test_p3_t48_unauthorized(self):
        doc = self.ready()
        for user in (self.operator, self.auditor, self.sales, self.manager):
            self.reject(lambda: doc.with_user(user).action_verify())
        self.assertEqual(doc.state, 'awaiting_inspection')

    def test_p3_t49_direct_state(self):
        doc = self.document()
        for user in (self.operator, self.inspector, self.dispatch_manager):
            self.reject(lambda: doc.with_user(user).with_context(ceramic_internal=True).write({'state': 'verified'}))
        self.assertEqual(doc.state, 'preparing')

    def test_p3_t50_no_stock_validation(self):
        doc = self.verified()
        self.assertNotEqual(doc.picking_id.state, 'done')
        self.assertEqual(doc.picking_id.move_line_ids.quantity, 8)

    def test_p3_t51_snapshot(self):
        doc = self.verified()
        snapshot = doc.snapshot_ids
        self.assertEqual(snapshot.payload['plan'][0]['quantity'], 8)
        self.assertEqual(snapshot.payload['picking_id'], doc.picking_id.id)
        self.product.name = 'Renamed Tile'
        self.assertEqual(snapshot.payload['requirements'][0]['snapshot'], doc.line_ids.packaging_snapshot)
        self.assertTrue(snapshot.fingerprint)

    def test_p3_t52_snapshot_immutable(self):
        doc = self.verified()
        self.reject(lambda: doc.snapshot_ids.write({'payload': {}}))
        self.reject(lambda: doc.snapshot_ids.unlink())
        self.reject(lambda: self.env['gt.ceramic.verification.snapshot'].with_user(self.inspector).create({'dispatch_id': doc.id, 'payload': {}, 'fingerprint': 'x'}))

    def test_p3_t53_quantity_stale(self):
        doc = self.verified()
        payload = dict(doc.snapshot_ids.payload)
        doc.picking_id.sudo().move_line_ids.quantity = 4
        self.assertEqual(doc.freshness_status, 'stale')
        self.assertFalse(doc.check_freshness())
        self.assertEqual(doc.state, 'stale')
        self.assertEqual(payload, doc.snapshot_ids.payload)

    def test_p3_t54_lot_stale(self):
        doc = self.verified()
        doc.picking_id.sudo().move_line_ids.lot_id = self.second_lot()
        self.assertFalse(doc.check_freshness())

    def test_p3_t55_package_stale(self):
        doc = self.verified()
        doc.picking_id.sudo().move_line_ids.result_package_id = self.env['stock.package'].create({'name': 'Changed'})
        self.assertFalse(doc.check_freshness())

    def test_p3_t56_requirement_stale(self):
        doc = self.verified()
        line = doc.line_ids.requirement_id.sale_line_id.sudo()
        vals = dict(line._requirement_values(), sale_line_id=line.id, reason='Changed notes', ceramic_notes='New requirement')
        self.env['gt.ceramic.revision.wizard'].create(vals).action_apply()
        self.assertFalse(doc.check_freshness())

    def test_p3_t57_observation_protected(self):
        doc = self.verified()
        self.reject(lambda: doc.observation_ids.with_user(self.operator).write({'boxes': 9}))
        self.assertEqual(doc.observation_ids.boxes, 2)
        # Trusted maintenance mutation simulates drift outside public ORM entry
        # points. Public writes above are rejected; freshness remains a second
        # line of defense for Phase 4 and does not rely on fingerprint secrecy.
        from ..models.dispatch_detail import Detail
        super(Detail, doc.observation_ids.sudo()).write({'boxes': 3})
        self.assertFalse(doc.check_freshness())
        self.assertEqual(doc.state, 'stale')
        self.assertEqual(doc.snapshot_ids.payload['physical']['observations'][0]['boxes'], 2)

    def test_p3_t58_chatter(self):
        doc = self.verified()
        doc.message_post(body='Transport note')
        self.assertTrue(doc.check_freshness())
        self.product.name = 'Cosmetic change'
        self.assertTrue(doc.check_freshness())

    def test_p3_t59_revisions(self):
        doc = self.verified()
        doc.with_user(self.dispatch_manager).reason = 'Recount required'
        new_id = doc.with_user(self.dispatch_manager).action_replace()['res_id']
        new = self.env['gt.ceramic.dispatch'].browse(new_id)
        self.assertEqual((doc.state, new.previous_id, new.revision), ('superseded', doc, 2))
        self.assertTrue(doc.snapshot_ids)
        self.assertTrue(new.is_current)

    def test_p3_t60_new_inspection_required(self):
        doc = self.verified()
        doc.with_user(self.dispatch_manager).reason = 'New inspection'
        new = self.env['gt.ceramic.dispatch'].browse(doc.with_user(self.dispatch_manager).action_replace()['res_id'])
        self.assertEqual(new.state, 'draft')
        self.assertFalse(new.observation_ids)
        self.assertFalse(new.snapshot_ids)
        self.assertTrue(all(c.result == 'pending' for c in new.checklist_ids))

    def test_p3_t61_partial(self):
        doc = self.document(qty=2400, ordered=4000)
        doc = self.ready(doc)
        self.assertTrue(doc.action_verify(), doc.results)
        self.assertEqual(doc.line_ids.boxes, 600)

    def test_p3_t62_backorder_independent(self):
        doc = self.verified(doc=self.document(qty=4, ordered=8))
        self.add_stock(quantity=8)
        doc.picking_id.sudo()._action_done()
        backorder = self.env['stock.picking'].search([('backorder_id', '=', doc.picking_id.id)])
        self.assertTrue(backorder)
        self.assertFalse(backorder.ceramic_dispatch_ids)
        self.assertEqual(backorder.move_ids.ceramic_requirement_id, doc.line_ids.requirement_id)

    def test_p3_t63_backorder_no_pallets(self):
        doc = self.document(qty=4, ordered=8)
        pallet = self.pallet(doc)
        doc = self.ready(doc, pallet_id=pallet.id)
        self.assertTrue(doc.action_verify())
        self.add_stock(quantity=8)
        doc.picking_id.sudo()._action_done()
        backorder = self.env['stock.picking'].search([('backorder_id', '=', doc.picking_id.id)])
        self.assertFalse(backorder.ceramic_dispatch_ids.pallet_ids)
        self.assertEqual(doc.actual_pallet_count, 1)

    def test_p3_t64_cancellation(self):
        doc = self.document()
        pallet = self.pallet(doc)
        doc = self.ready(doc, pallet_id=pallet.id)
        self.assertTrue(doc.action_verify())
        doc.picking_id.sudo().action_cancel()
        self.assertEqual(doc.state, 'cancelled')
        self.assertFalse(pallet.active_claim)
        self.assertTrue(doc.snapshot_ids)

    def test_p3_t65_company_access(self):
        doc = self.document()
        outsider = self.make_user('phase3_other', 'warehouse_operator')
        outsider.write({'company_id': self.other_company.id, 'company_ids': [Command.set([self.other_company.id])]})
        self.reject(lambda: doc.with_user(outsider).read(['name']))

    def test_p3_t66_child_company(self):
        doc = self.document()
        self.reject(lambda: self.env['gt.ceramic.dispatch.observation'].with_user(self.operator).create({'dispatch_id': doc.id, 'company_id': self.other_company.id, 'raw_product': 'X'}))
        self.assertFalse(doc.observation_ids)

    def test_p3_t67_evidence_access(self):
        doc = self.document()
        attachment = self.env['ir.attachment'].with_user(self.operator).create({'name': 'Inspection.txt', 'raw': b'private', 'res_model': doc._name, 'res_id': doc.id})
        outsider = self.make_user('phase3_evidence_other', 'warehouse_operator')
        outsider.write({'company_id': self.other_company.id, 'company_ids': [Command.set([self.other_company.id])]})
        self.reject(lambda: attachment.with_user(outsider).read(['raw']))
        self.reject(lambda: attachment.with_user(self.operator).write({'public': True}))

    def test_p3_t68_final_evidence(self):
        doc = self.document()
        attachment = self.env['ir.attachment'].with_user(self.operator).create({'name': 'Inspection.txt', 'raw': b'original', 'res_model': doc._name, 'res_id': doc.id})
        doc = self.verified(doc=doc, evidence_id=attachment.id)
        self.reject(lambda: attachment.with_user(self.operator).write({'raw': b'replaced'}))
        self.reject(lambda: attachment.with_user(self.operator).unlink())
        self.assertEqual(bytes(attachment.raw), b'original')

    def test_p3_t69_identifier(self):
        doc = self.document()
        self.assertEqual(doc.lookup_identifier('lot', self.lot.name)['ids'], self.lot.ids)
        self.product.barcode = '000123'
        self.assertEqual(doc.lookup_identifier('product', '000123')['ids'], self.product.ids)

    def test_p3_t70_ambiguous(self):
        doc = self.document()
        product = self.env['product.product'].create({'name': 'Other tracked', 'tracking': 'lot', 'is_storable': True})
        self.make_lot(product_id=product.id)
        result = doc.lookup_identifier('lot', self.lot.name)
        self.assertEqual(result['status'], 'ambiguous')
        self.assertTrue(result['requires_selection'])

    def test_p3_t71_unknown_identifier(self):
        doc = self.document()
        count = self.env['stock.lot'].search_count([])
        self.assertEqual(doc.lookup_identifier('lot', 'UNKNOWN')['status'], 'unknown')
        self.assertEqual(self.env['stock.lot'].search_count([]), count)
        obs = self.observe(doc, raw_lot='UNKNOWN', lot_id=False)
        self.assertEqual(obs.raw_lot, 'UNKNOWN')

    @mute_logger('odoo.sql_db')
    def test_p3_t72_current_constraint(self):
        doc = self.document()
        self.env.flush_all()
        self.reject(lambda: self.env.cr.execute('INSERT INTO gt_ceramic_dispatch (name, company_id, picking_id, revision, is_current, operator_id, state) VALUES (%s,%s,%s,%s,true,%s,%s)', ['Race', self.company.id, doc.picking_id.id, 2, self.operator.id, 'draft']), IntegrityError)
        self.assertEqual(len(doc.picking_id.ceramic_dispatch_ids), 1)

    def test_p3_t73_active_claim_constraint(self):
        self.test_p3_t26_active_claim()

    def test_p3_t74_snapshot_constraint(self):
        doc = self.verified()
        self.reject(lambda: doc.action_verify())
        self.assertEqual(len(doc.snapshot_ids), 1)

    def test_p3_t75_transaction_rollback(self):
        doc = self.ready()
        snapshot_type = type(self.env['gt.ceramic.verification.snapshot'])
        with patch.object(snapshot_type, '_create_snapshot', side_effect=ValidationError('Injected snapshot failure')):
            self.reject(lambda: doc.action_verify())
        self.assertEqual(doc.state, 'awaiting_inspection')
        self.assertFalse(doc.snapshot_ids)
        self.assertTrue(doc.action_verify())

    def test_p3_t76_phase_foundation(self):
        doc = self.verified()
        self.assertEqual(doc.line_ids.requirement_id.packaging(8)['full_boxes'], 2)
        self.assertTrue(doc.line_ids.requirement_id.evaluate_lot(self.lot)['eligible'])

    def test_backend_ui_contracts(self):
        from lxml import etree
        for user in (self.operator, self.inspector, self.dispatch_manager, self.auditor, self.sales):
            model = self.env['gt.ceramic.dispatch'].with_user(user)
            for kind, xmlid in [('form', 'view_dispatch_form'), ('list', 'view_dispatch_list'), ('search', 'view_dispatch_search')]:
                result = model.get_view(self.env.ref('gt_ceramic_dispatch_control.' + xmlid).id, kind)
                arch = etree.fromstring(result['arch'])
                self.assertEqual(arch.tag, kind)
            self.assertTrue(model._fields['picking_id'].required)
            self.assertTrue(model._fields['company_id'].required)
        self.assertIn('dispatch_id', self.env['gt.ceramic.dispatch.observation']._fields['line_id'].domain)
        self.assertTrue(self.env.ref('gt_ceramic_dispatch_control.menu_dispatch_inspection').action)
        self.assertFalse(any(f.type == 'monetary' for f in self.env['gt.ceramic.dispatch']._fields.values()))

    def test_large_dispatch(self):
        import logging
        picking = self.prepared(qty=4, ordered=120)
        moves = [picking.move_ids]
        product_lots = [(self.product, [self.lot])]
        for index in range(2):
            product = self.env['product.product'].create({'name': 'Large Ceramic %s' % index, 'tracking': 'lot', 'is_storable': True})
            self.make_profile(product_id=product.id)
            lot = self.make_lot(product_id=product.id, name='LARGE-%s-0' % index)
            self.make_metadata(lot_id=lot.id)
            line = self.env['sale.order.line'].create({'order_id': picking.move_ids.sale_line_id.order_id.id,
                'product_id': product.id, 'product_uom_qty': 120})
            moves.append(line.move_ids.filtered(lambda m: m.picking_id == picking))
            product_lots.append((product, [lot]))
        for index, (product, lots) in enumerate(product_lots):
            for j in range(2):
                lot = self.make_lot(product_id=product.id, name='LARGE-%s-%s' % (index, j + 1))
                self.make_metadata(lot_id=lot.id)
                lots.append(lot)
            move = moves[index]
            move._do_unreserve()
            # Unreservation deliberately retains explicitly picked execution.
            # Replace the one initial prepared fixture row before adding 30 rows.
            move.move_line_ids.unlink()
            self.env['stock.move.line'].create([{'picking_id': picking.id, 'move_id': move.id,
                'product_id': product.id, 'lot_id': lot.id, 'uom_id': product.uom_id.id, 'quantity': 4,
                'picked': True, 'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id}
                for lot in lots for _ in range(10)])
        started = time.perf_counter()
        doc = self.document(picking)
        for index, line in enumerate(doc.line_ids.sorted('id')):
            self.observe(doc, line_id=line.id, product_id=line.product_id.id, lot_id=line.lot_id.id,
                boxes=line.boxes, shade=line.shade, calibre=line.calibre, batch=line.batch,
                pallet_id=self.pallet(doc, 'LARGE-%s' % index).id)
        self.assertEqual(len(picking.move_line_ids), 90)
        self.assertEqual(len(doc.line_ids), 9)
        self.assertEqual(len(doc.line_ids.product_id), 3)
        self.assertEqual(doc.totals['pieces'], 360)
        self.assertEqual(doc.actual_pallet_count, 9)
        self.assertNotIn('QUANTITY_SHORTAGE', self.codes(doc))
        logging.getLogger(__name__).info('P3_PERFORMANCE execution_rows=90 products=3 lots=9 pallets=9 elapsed_seconds=%.6f', time.perf_counter() - started)

    def test_context_defaults_cannot_forge_evidence(self):
        picking = self.prepared()
        action = picking.with_user(self.operator).with_context(default_state='verified', default_verified_by=self.operator.id,
            default_is_current=False).action_ceramic_prepare()
        doc = self.env['gt.ceramic.dispatch'].browse(action['res_id']).with_user(self.operator)
        self.assertEqual(doc.state, 'draft')
        self.assertTrue(doc.is_current)
        self.assertFalse(doc.verified_by)
        line = doc.line_ids
        obs = self.env['gt.ceramic.dispatch.observation'].with_user(self.operator).with_context(
            default_reviewed_by=self.inspector.id, default_inspector_boxes=999).create({'dispatch_id': doc.id,
                'line_id': line.id, 'product_id': line.product_id.id, 'lot_id': line.lot_id.id, 'boxes': 2})
        self.assertFalse(obs.reviewed_by)
        self.assertEqual(obs.inspector_boxes, 0)
        pallet = self.env['gt.ceramic.dispatch.pallet'].with_user(self.operator).with_context(default_active_claim=False).create({'dispatch_id': doc.id, 'identifier': 'DEFAULT-CLAIM'})
        self.assertTrue(pallet.active_claim)
        self.assertTrue(all(c.result == 'pending' and not c.checked_by for c in doc.checklist_ids))

    def test_context_attachment_cannot_bypass_finalization(self):
        doc = self.verified()
        self.reject(lambda: self.env['ir.attachment'].with_user(self.operator).with_context(
            default_res_model=doc._name, default_res_id=doc.id).create({'name': 'Late', 'raw': b'late'}))

    def test_submitted_operator_and_inspector_evidence_protected(self):
        doc = self.document()
        obs = self.observe(doc)
        doc.action_submit()
        self.reject(lambda: obs.with_user(self.operator).write({'boxes': 4}))
        self.reject(lambda: obs.with_user(self.inspector).write({'boxes': 4}))
        doc.with_user(self.inspector).write({'observation_ids': [Command.update(obs.id, {'inspector_boxes': 2})]})
        self.recount(obs)
        self.reject(lambda: obs.with_user(self.inspector).write({'inspector_boxes': 99}))
        self.assertEqual((obs.boxes, obs.inspector_boxes), (2, 2))

    def test_package_role_and_missing_contents(self):
        picking = self.prepared()
        package = self.env['stock.package'].create({'name': 'DESTINATION-ONLY'})
        picking.move_line_ids.result_package_id = package
        doc = self.document(picking)
        self.reject(lambda: self.pallet(doc, package_id=package.id, package_role='source'))
        self.pallet(doc, package_id=package.id)
        self.observe(doc)
        self.assertIn('PALLET_CONTENT_MISMATCH', self.codes(doc))

    def test_relevant_na_is_rejected(self):
        doc = self.document(qty=7)
        self.observe(doc, pallet_id=self.pallet(doc).id)
        doc.action_submit()
        for code in ('loose', 'pallets', 'contents'):
            self.reject(lambda: doc.checklist_ids.filtered(lambda c: c.code == code).with_user(self.inspector).write({'result': 'na', 'reason': 'Irrelevant'}))

    def test_exact_pallet_reconciliation_example(self):
        product = self.env['product.product'].create({'name': 'Two piece box', 'is_storable': True, 'tracking': 'lot'})
        self.make_profile(product_id=product.id, pieces_per_box=2, printed_coverage=1.44)
        lot = self.make_lot(product_id=product.id, name='EXAMPLE')
        self.make_metadata(lot_id=lot.id)
        doc = self.document(qty=200, ordered=200, product=product, lot=lot)
        for name, boxes in [('A', 40), ('B', 35), ('C', 20)]:
            self.observe(doc, boxes=boxes, pallet_id=self.pallet(doc, name).id)
        self.observe(doc, boxes=5)
        totals = doc.totals
        self.assertEqual((totals['boxes'], totals['pieces'], totals['actual_pallets'], totals['unpalletized_boxes'], totals['estimated_pallets']), (100, 200, 3, 5, 3))
        self.assertAlmostEqual(totals['area_sqm'], 144)
        self.assertNotIn('PALLET_CAPACITY_EXCEEDED', self.codes(doc))

    def test_cross_phase_standard_receipt(self):
        receipt = self.env['stock.picking'].create({'picking_type_id': self.warehouse.in_type_id.id,
            'location_id': self.env.ref('stock.stock_location_suppliers').id, 'location_dest_id': self.warehouse.lot_stock_id.id,
            'partner_id': self.partner.id, 'company_id': self.company.id})
        move = self.env['stock.move'].create({'picking_id': receipt.id, 'product_id': self.product.id,
            'product_uom_qty': 8, 'uom_id': self.product.uom_id.id, 'location_id': receipt.location_id.id,
            'location_dest_id': receipt.location_dest_id.id, 'company_id': self.company.id})
        receipt.action_confirm()
        self.env['stock.move.line'].create({'picking_id': receipt.id, 'move_id': move.id, 'product_id': self.product.id,
            'lot_id': self.lot.id, 'quantity': 8, 'picked': True, 'uom_id': self.product.uom_id.id,
            'location_id': receipt.location_id.id, 'location_dest_id': receipt.location_dest_id.id})
        receipt._action_done()
        self.assertEqual(receipt.state, 'done')
        doc = self.verified()
        self.assertNotEqual(doc.picking_id.state, 'done')
        self.assertEqual(doc.snapshot_ids.payload['plan'][0]['quantity'], 8)

    def test_partial_unpicked_move_is_not_shortage(self):
        picking = self.prepared(qty=4, ordered=8)
        remaining = picking.move_ids.copy({'picking_id': picking.id, 'move_line_ids': [], 'picked': False, 'product_uom_qty': 4})
        remaining._action_confirm(merge=False)
        doc = self.document(picking)
        self.assertEqual(sum(doc.line_ids.mapped('quantity')), 4)
        self.assertTrue(self.ready(doc).action_verify())

    def test_mixed_nonceramic_package_scope(self):
        picking = self.prepared()
        product = self.env['product.product'].create({'name': 'Unrelated package content', 'is_storable': True})
        move = self.env['stock.move'].create({'picking_id': picking.id, 'product_id': product.id,
            'product_uom_qty': 5, 'uom_id': product.uom_id.id, 'location_id': picking.location_id.id,
            'location_dest_id': picking.location_dest_id.id, 'company_id': self.company.id})
        move._action_confirm()
        self.env['stock.move.line'].create({'picking_id': picking.id, 'move_id': move.id, 'product_id': product.id,
            'quantity': 5, 'uom_id': product.uom_id.id, 'picked': True,
            'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id})
        package = self.env['stock.package'].create({'name': 'MIXED-CERAMIC-ORDINARY'})
        picking.move_line_ids.result_package_id = package
        doc = self.document(picking)
        pallet = self.pallet(doc, package_id=package.id)
        self.assertEqual(doc.line_ids.product_id, self.product)
        self.assertTrue(self.ready(doc, pallet_id=pallet.id).action_verify())

    def test_completed_lifecycle_allows_pallet_identifier_reuse(self):
        doc = self.document()
        pallet = self.pallet(doc)
        self.assertTrue(self.ready(doc, pallet_id=pallet.id).action_verify())
        self.add_stock(quantity=8)
        doc.picking_id.sudo()._action_done()
        self.assertFalse(pallet.active_claim)
        new_pallet = self.pallet(self.document())
        self.assertEqual(new_pallet.identifier, pallet.identifier)
        self.assertTrue(new_pallet.active_claim)

    def test_source_package_scope(self):
        picking = self.prepared()
        package = self.env['stock.package'].create({'name': 'SOURCE-PHYSICAL'})
        picking.move_line_ids.package_id = package
        doc = self.document(picking)
        pallet = self.pallet(doc, package_id=package.id, package_role='source')
        self.assertTrue(self.ready(doc, pallet_id=pallet.id).action_verify())

    def test_mixed_product_pallet_preserves_separate_reconciliation(self):
        picking = self.prepared()
        product = self.env['product.product'].create({'name': 'Other Ceramic', 'tracking': 'lot', 'is_storable': True})
        self.make_profile(product_id=product.id)
        lot = self.make_lot(product_id=product.id, name='OTHER-TILE')
        self.make_metadata(lot_id=lot.id)
        order = picking.move_ids.sale_line_id.order_id
        line = self.env['sale.order.line'].create({'order_id': order.id, 'product_id': product.id, 'product_uom_qty': 8})
        move = line.move_ids.filtered(lambda m: m.location_dest_id.usage == 'customer')[:1]
        self.assertEqual(move.picking_id, picking)
        self.env['stock.move.line'].create({'picking_id': picking.id, 'move_id': move.id, 'product_id': product.id,
            'lot_id': lot.id, 'quantity': 8, 'uom_id': product.uom_id.id, 'picked': True,
            'location_id': picking.location_id.id, 'location_dest_id': picking.location_dest_id.id})
        doc = self.document(picking)
        pallet = self.pallet(doc)
        for plan in doc.line_ids:
            self.observe(doc, line_id=plan.id, product_id=plan.product_id.id, lot_id=plan.lot_id.id,
                         boxes=plan.boxes, shade=plan.shade, calibre=plan.calibre, batch=plan.batch, pallet_id=pallet.id)
        doc.action_submit()
        for obs in doc.observation_ids:
            self.recount(obs)
        doc.checklist_ids.with_user(self.inspector).write({'result': 'pass'})
        self.assertTrue(doc.with_user(self.inspector).action_verify(), doc.results)
        self.assertEqual(pallet.product_count, 2)
        self.assertTrue(any(r['code'] == 'UNSUPPORTED_CONFIGURATION' and r['severity'] == 'warning' for r in doc.results))

    def test_real_two_company_verification_isolation(self):
        company = self.other_company
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', company.id)], limit=1)
        if not warehouse:
            warehouse = self.env['stock.warehouse'].create({'name': 'Company B Warehouse', 'code': 'P3B', 'company_id': company.id})
        self.env['gt.ceramic.profile'].create({'company_id': company.id, 'product_id': self.product.id,
            'length_mm': 600, 'width_mm': 600, 'pieces_per_box': 4, 'boxes_per_pallet': 40})
        shade = self.env['gt.ceramic.shade'].create({'company_id': company.id, 'code': '001-A', 'name': 'B Shade'})
        calibre = self.env['gt.ceramic.calibre'].create({'company_id': company.id, 'code': '002-C', 'name': 'B Calibre'})
        lot = self.make_lot(company_id=company.id, name='GT091-LOT')
        self.env['gt.ceramic.lot.profile'].create({'company_id': company.id, 'lot_id': lot.id,
            'shade_id': shade.id, 'calibre_id': calibre.id, 'production_batch': 'BATCH-001'})
        operator = self.make_user('p3_company_b_operator', 'warehouse_operator')
        inspector = self.make_user('p3_company_b_inspector', 'dispatch_inspector')
        for user in (operator, inspector):
            user.write({'company_id': company.id, 'company_ids': [Command.set(company.ids)],
                'group_ids': [Command.link(self.env.ref('stock.group_stock_user').id)]})
        order = self.env['sale.order'].with_company(company).create({'partner_id': self.partner.id, 'company_id': company.id, 'warehouse_id': warehouse.id})
        line = self.env['sale.order.line'].with_company(company).create({'order_id': order.id, 'product_id': self.product.id, 'product_uom_qty': 8})
        order.action_confirm()
        picking = order.picking_ids
        move = picking.move_ids
        self.env['stock.move.line'].with_company(company).create({'picking_id': picking.id, 'move_id': move.id,
            'product_id': self.product.id, 'lot_id': lot.id, 'quantity': 8, 'picked': True,
            'uom_id': self.product.uom_id.id, 'location_id': move.location_id.id, 'location_dest_id': move.location_dest_id.id})
        doc_a = self.document()
        self.pallet(doc_a, 'RETURNABLE-001')
        action = picking.with_user(operator).with_context(allowed_company_ids=company.ids).action_ceramic_prepare()
        doc_b = self.env['gt.ceramic.dispatch'].browse(action['res_id']).with_user(operator).with_context(allowed_company_ids=company.ids)
        doc_b.inspector_id = inspector
        doc_b.action_start()
        pallet = self.env['gt.ceramic.dispatch.pallet'].with_user(operator).with_context(allowed_company_ids=company.ids).create({'dispatch_id': doc_b.id, 'identifier': 'RETURNABLE-001'})
        plan = doc_b.line_ids
        obs = self.env['gt.ceramic.dispatch.observation'].with_user(operator).with_context(allowed_company_ids=company.ids).create({'dispatch_id': doc_b.id, 'line_id': plan.id, 'product_id': self.product.id,
            'lot_id': lot.id, 'boxes': 2, 'shade': '001-A', 'calibre': '002-C', 'batch': 'BATCH-001', 'pallet_id': pallet.id})
        doc_b.action_submit()
        obs.with_user(inspector).write({'confirm_recount': True, 'inspector_boxes': 2, 'inspector_loose': 0,
            'inspector_product_id': self.product.id, 'inspector_lot_id': lot.id, 'inspector_shade': '001-A',
            'inspector_calibre': '002-C', 'inspector_batch': 'BATCH-001'})
        doc_b.checklist_ids.with_user(inspector).write({'result': 'pass'})
        self.assertTrue(doc_b.with_user(inspector).action_verify())
        self.reject(lambda: doc_b.with_user(self.operator).with_context(allowed_company_ids=self.company.ids).read(['name']))
        self.reject(lambda: doc_a.with_user(operator).with_context(allowed_company_ids=company.ids).read(['name']))
        self.reject(lambda: doc_b.snapshot_ids.with_user(self.auditor).with_context(allowed_company_ids=self.company.ids).read(['payload']))
