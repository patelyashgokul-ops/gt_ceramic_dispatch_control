# Copyright 2026 Golok Technology. License OPL-1.
import json
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import AccessError, ValidationError, UserError
from odoo.tests import tagged

from .common import CeramicCase


@tagged('post_install', '-at_install')
class TestPhase2(CeramicCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env['res.partner'].create({'name': 'Ceramic Customer'})
        cls.sales.write({'group_ids': [Command.link(cls.env.ref('sales_team.group_sale_salesman').id),
                                       Command.link(cls.env.ref('stock.group_stock_user').id)]})
        cls.warehouse = cls.env['stock.warehouse'].search([('company_id', '=', cls.company.id)], limit=1)

    def setUp(self):
        super().setUp()
        self.metadata = self.make_metadata()

    def sale(self, **overrides):
        order = self.env['sale.order'].create({'partner_id': self.partner.id, 'company_id': self.company.id,
                                               'warehouse_id': self.warehouse.id, 'user_id': self.sales.id})
        vals = {'order_id': order.id, 'product_id': self.product.id, 'product_uom_qty': 8,
                'ceramic_loose_allowed': True}
        vals.update(overrides)
        return self.env['sale.order.line'].create(vals)

    def confirmed(self, **overrides):
        line = self.sale(**overrides)
        line.order_id.action_confirm()
        self.assertTrue(line.ceramic_requirement_id)
        return line

    def reject(self, operation, exception=(ValidationError, AccessError, UserError)):
        with self.assertRaises(exception), self.env.cr.savepoint():
            operation()

    def planning(self, line, mode='availability', **overrides):
        vals = {'sale_line_id': line.id, 'mode': mode}
        vals.update(overrides)
        return self.env['gt.ceramic.planning'].create(vals)

    def revise(self, line, **overrides):
        vals = dict(line._requirement_values(), sale_line_id=line.id, reason='Customer requested a change')
        vals.update(overrides)
        return self.env['gt.ceramic.revision.wizard'].create(vals)

    def deliver(self, line, qty=4, lot=None, legacy=False):
        lot = lot or self.lot
        self.add_stock(lot=lot, quantity=qty)
        move = line.move_ids.filtered(lambda m: m.state not in ('done', 'cancel') and m.location_dest_id.usage == 'customer')[:1]
        move._do_unreserve()
        self.env['stock.move.line'].create({'move_id': move.id, 'picking_id': move.picking_id.id,
            'product_id': self.product.id, 'uom_id': self.product.uom_id.id, 'quantity': qty,
            'lot_id': lot.id, 'location_id': move.location_id.id, 'location_dest_id': move.location_dest_id.id})
        move.picked = True
        if legacy:
            self.complete_legacy_fixture(move.picking_id)
        else:
            self.verify_stock_picking(move.picking_id)
            move.picking_id._action_done()
        return move

    def returned(self, move, qty=4):
        picking = move.picking_id._create_return()
        rmove = picking.move_ids.filtered(lambda m: m.origin_returned_move_id == move)
        rmove.product_uom_qty = qty
        picking.action_confirm()
        rmove._do_unreserve()
        self.env['stock.move.line'].create({'move_id': rmove.id, 'picking_id': picking.id,
            'product_id': self.product.id, 'uom_id': self.product.uom_id.id, 'quantity': qty,
            'lot_id': self.lot.id, 'location_id': rmove.location_id.id, 'location_dest_id': rmove.location_dest_id.id})
        rmove.picked = True
        picking._action_done()
        return rmove

    def other_shade(self):
        return self.env['gt.ceramic.shade'].create({'company_id': self.company.id, 'code': 'OTHER', 'name': 'Other Shade'})

    def test_p2_t01_company_profile(self):
        line = self.sale()
        self.assertEqual(line.ceramic_profile_id, self.profile)
        self.reject(lambda: line.write({'ceramic_controlled': False}))

    def test_p2_t02_nonceramic(self):
        product = self.env['product.product'].create({'name': 'Ordinary', 'is_storable': True})
        line = self.sale(product_id=product.id, product_uom_qty=1.5)
        line.order_id.action_confirm()
        self.assertFalse(line.ceramic_requirement_id)
        self.assertFalse(line.move_ids.ceramic_requirement_id)

    def test_p2_t03_required_codes(self):
        line = self.sale(ceramic_shade_id=self.shade.id, ceramic_calibre_id=self.calibre.id)
        self.assertEqual((line.ceramic_shade_id, line.ceramic_calibre_id), (self.shade, self.calibre))

    def test_p2_t04_specific_requires_lot(self):
        self.reject(lambda: self.sale(ceramic_policy='specific_lot'))

    def test_p2_t05_wrong_product(self):
        product = self.env['product.product'].create({'name': 'Other Product', 'is_storable': True, 'tracking': 'lot'})
        lot = self.make_lot(product_id=product.id)
        self.reject(lambda: self.sale(ceramic_lot_id=lot.id))

    def test_p2_t06_cross_company_shade(self):
        shade = self.env['gt.ceramic.shade'].create({'company_id': self.other_company.id, 'code': 'X', 'name': 'X'})
        self.reject(lambda: self.sale(ceramic_shade_id=shade.id))

    def test_p2_t07_cross_company_calibre(self):
        calibre = self.env['gt.ceramic.calibre'].create({'company_id': self.other_company.id, 'code': 'X', 'name': 'X'})
        self.reject(lambda: self.sale(ceramic_calibre_id=calibre.id))

    def test_p2_t08_cross_company_lot(self):
        lot = self.make_lot(company_id=self.other_company.id)
        self.reject(lambda: self.sale(ceramic_lot_id=lot.id))

    def test_p2_t09_lot_shade(self):
        self.reject(lambda: self.sale(ceramic_shade_id=self.other_shade().id, ceramic_lot_id=self.lot.id))

    def test_p2_t10_lot_calibre(self):
        calibre = self.env['gt.ceramic.calibre'].create({'company_id': self.company.id, 'code': 'OTHER', 'name': 'Other'})
        self.reject(lambda: self.sale(ceramic_calibre_id=calibre.id, ceramic_lot_id=self.lot.id))

    def test_p2_t11_loose_and_fractional(self):
        self.reject(lambda: self.sale(product_uom_qty=5, ceramic_loose_allowed=False))
        self.reject(lambda: self.sale(product_uom_qty='4.0000000000000000001'))

    def test_p2_t12_unsupported_uom(self):
        self.reject(lambda: self.sale(product_uom_id=self.env.ref('uom.product_uom_kgm').id))

    def test_p2_t13_confirmation(self):
        line = self.confirmed()
        req = line.ceramic_requirement_id
        self.assertEqual(req.sale_line_id, line)
        self.assertEqual(req.confirmed_by, self.env.user)
        self.assertEqual(req.revision, 1)

    def test_p2_t14_snapshot(self):
        req = self.confirmed().ceramic_requirement_id
        data = json.loads(req.snapshot)
        self.assertEqual(data['pieces_per_box'], 4)
        self.assertEqual(data['profile_id'], self.profile.id)
        self.assertEqual(data['product_name'], self.product.name)
        self.assertEqual(req.packaging(8)['full_boxes'], 2)

    def test_p2_t15_idempotent(self):
        line = self.confirmed()
        req = line._confirm_requirement()
        self.assertEqual(req, line.ceramic_requirement_id)
        self.assertEqual(self.env['gt.ceramic.requirement'].search_count([('sale_line_id', '=', line.id)]), 1)

    def test_p2_t16_failed_confirmation_rollback(self):
        line = self.sale()
        before = self.env['gt.ceramic.requirement'].search_count([])
        rule_class = type(self.env['stock.rule'])
        with patch.object(rule_class, 'run', side_effect=UserError('Forced procurement failure')):
            self.reject(lambda: line.order_id.action_confirm())
        self.assertFalse(line.ceramic_requirement_id)
        self.assertEqual(self.env['gt.ceramic.requirement'].search_count([]), before)
        self.assertEqual(line.order_id.state, 'draft')

    def test_p2_t17_move_propagation(self):
        line = self.confirmed()
        self.assertEqual(line.move_ids.ceramic_requirement_id, line.ceramic_requirement_id)

    def test_p2_t18_distinct_merge(self):
        first = self.confirmed()
        second = self.env['sale.order.line'].create({'order_id': first.order_id.id, 'product_id': self.product.id,
            'product_uom_qty': 4, 'ceramic_loose_allowed': True})
        second._action_launch_stock_rule()
        self.assertNotEqual(first.ceramic_requirement_id, second.ceramic_requirement_id)
        moves = (first.move_ids | second.move_ids).filtered(lambda m: m.state != 'cancel')
        moves._merge_moves()
        self.assertEqual(len(moves.exists().filtered(lambda m: m.state != 'cancel')), 2)

    def test_p2_t19_revision_preserves(self):
        line = self.confirmed()
        old = line.ceramic_requirement_id
        self.revise(line, ceramic_shade_id=self.shade.id).action_apply()
        self.assertNotEqual(line.ceramic_requirement_id, old)
        self.assertFalse(old.ceramic_shade_id)
        self.assertEqual(line.ceramic_requirement_id.previous_id, old)
        self.assertEqual(line.move_ids.ceramic_requirement_id, line.ceramic_requirement_id)

    def test_p2_t20_immutable(self):
        line = self.confirmed()
        self.reject(lambda: line.ceramic_requirement_id.write({'ceramic_notes': 'Bypass'}))
        self.reject(lambda: line.with_context(ceramic_revision=True).write({'ceramic_notes': 'Bypass'}))
        self.reject(lambda: line.write({'ceramic_requirement_id': False}))
        self.reject(lambda: self.env['gt.ceramic.requirement'].create({}))

    def test_p2_t21_completed_change(self):
        line = self.confirmed()
        self.deliver(line)
        self.reject(lambda: self.revise(line, ceramic_shade_id=self.other_shade().id).action_apply())

    def test_p2_t22_eligible(self):
        req = self.confirmed(ceramic_shade_id=self.shade.id, ceramic_calibre_id=self.calibre.id).ceramic_requirement_id
        self.assertTrue(req.evaluate_lot(self.lot)['eligible'])
        self.assertTrue(req.evaluate_lot(self.lot.id)['eligible'])

    def test_p2_t23_wrong_shade(self):
        req = self.confirmed(ceramic_shade_id=self.other_shade().id).ceramic_requirement_id
        self.assertEqual(req.evaluate_lot(self.lot)['reason_code'], 'SHADE_MISMATCH')

    def test_p2_t24_wrong_calibre(self):
        calibre = self.env['gt.ceramic.calibre'].create({'company_id': self.company.id, 'code': 'Z', 'name': 'Z'})
        req = self.confirmed(ceramic_calibre_id=calibre.id).ceramic_requirement_id
        self.assertEqual(req.evaluate_lot(self.lot)['reason_code'], 'CALIBRE_MISMATCH')

    def test_p2_t25_missing_metadata(self):
        lot = self.make_lot(name='UNCLASSIFIED')
        self.assertEqual(self.confirmed().ceramic_requirement_id.evaluate_lot(lot)['reason_code'], 'MISSING_LOT_METADATA')

    def test_p2_t26_specific_excludes(self):
        lot = self.make_lot(name='OTHER')
        self.make_metadata(lot_id=lot.id)
        req = self.confirmed(ceramic_policy='specific_lot', ceramic_lot_id=self.lot.id).ceramic_requirement_id
        self.assertEqual(req.evaluate_lot(lot)['reason_code'], 'SPECIFIC_LOT_MISMATCH')

    def test_p2_t27_mixed_constraints(self):
        req = self.confirmed(ceramic_policy='mixed', ceramic_mixed_reason='Decorative blend', ceramic_shade_id=self.other_shade().id).ceramic_requirement_id
        self.assertEqual(req.evaluate_lot(self.lot)['reason_code'], 'SHADE_MISMATCH')
        self.reject(lambda: self.sale(ceramic_policy='mixed'))

    def test_p2_t28_source_scope(self):
        location = self.add_stock(quantity=12)
        line = self.sale()
        rows = self.planning(line, source_location_id=location.id)._availability()
        self.assertEqual(rows[0]['on_hand'], 12)

    def test_p2_t29_other_warehouse(self):
        warehouse = self.env['stock.warehouse'].create({'name': 'Other Warehouse', 'code': 'GT2', 'company_id': self.company.id})
        self.env['stock.quant']._update_available_quantity(self.product, warehouse.lot_stock_id, 99, lot_id=self.lot)
        self.assertEqual(self.planning(self.sale())._availability(), [])

    def test_p2_t30_company_stock(self):
        self.add_stock(quantity=4)
        line = self.sale()
        warehouse = self.env['stock.warehouse'].search([('company_id', '=', self.other_company.id)], limit=1)
        self.reject(lambda: self.planning(line, warehouse_id=warehouse.id)._availability())

    def test_p2_t31_other_reservations(self):
        self.add_stock(quantity=12)
        first = self.confirmed()
        first.move_ids._action_assign()
        rows = self.planning(self.sale())._availability()
        self.assertEqual(rows[0]['reserved'], 8)
        self.assertEqual(rows[0]['free'], 4)
        self.assertEqual(rows[0]['details']['reserved_for_requirement'], 0)

    def test_p2_t32_own_reservations(self):
        self.add_stock(quantity=12)
        line = self.confirmed()
        line.move_ids._action_assign()
        row = self.planning(line)._availability()[0]
        self.assertEqual(row['details']['available_for_requirement'], 12)
        self.assertEqual(row['details']['reserved_for_requirement'], 8)

    def test_p2_t33_shortage(self):
        self.add_stock(quantity=4)
        row = self.planning(self.sale())._availability()[0]
        self.assertTrue(row['eligible'])
        self.assertEqual(row['details']['stock_reason_code'], 'INSUFFICIENT_STOCK')

    def test_p2_t34_readonly_planner(self):
        self.add_stock(quantity=12)
        line = self.confirmed()
        quants = self.env['stock.quant'].search([('lot_id', '=', self.lot.id)])
        before = quants.read(['quantity', 'reserved_quantity'])
        wizard = self.planning(line)
        wizard.action_refresh()
        self.assertTrue(wizard.calculated_at)
        self.assertEqual(before, quants.read(['quantity', 'reserved_quantity']))

    def test_p2_t35_completed_history(self):
        line = self.confirmed()
        move = self.deliver(line)
        rows = self.planning(line, 'history')._history()
        self.assertEqual(rows[0]['history_line_id'], move.move_line_ids.id)
        self.assertEqual(rows[0]['details']['gross_delivered'], 4)

    def test_p2_t36_uncompleted_excluded(self):
        line = self.confirmed()
        self.add_stock(quantity=4)
        line.move_ids._action_assign()
        self.assertEqual(self.planning(line, 'history')._history(), [])
        line.order_id._action_cancel()
        self.assertEqual(self.planning(line, 'history')._history(), [])

    def test_p2_t37_other_customer(self):
        line = self.confirmed()
        self.deliver(line)
        target = self.sale()
        target.order_id.partner_id = self.env['res.partner'].create({'name': 'Different Customer'})
        self.assertEqual(self.planning(target, 'history')._history(), [])

    def history_copy(self, exact=False):
        original = self.confirmed()
        self.deliver(original)
        target = self.sale()
        wizard = self.planning(target, 'history')
        wizard.action_refresh()
        wizard.write({'selected_row_id': wizard.row_ids[:1].id, 'acknowledge_legacy': True,
                      'copy_mode': 'specific_lot' if exact else 'shade_calibre'})
        wizard.action_copy_history()
        return target

    def test_p2_t38_copy_codes(self):
        target = self.history_copy()
        self.assertEqual(target.ceramic_shade_id, self.shade)
        self.assertEqual(target.ceramic_calibre_id, self.calibre)

    def test_p2_t39_copy_lot(self):
        target = self.history_copy(exact=True)
        self.assertEqual(target.ceramic_lot_id, self.lot)
        self.assertEqual(target.ceramic_policy, 'specific_lot')

    def test_p2_t40_missing_history_metadata(self):
        lot = self.make_lot(name='LEGACY')
        line = self.confirmed()
        self.deliver(line, lot=lot, legacy=True)
        row = self.planning(line, 'history')._history()[0]
        self.assertFalse(row['eligible'])
        self.assertEqual(row['reason_code'], 'UNKNOWN_METADATA')

    def test_p2_t41_legacy_reliability(self):
        line = self.confirmed()
        self.deliver(line, legacy=True)
        target = self.sale()
        wizard = self.planning(target, 'history')
        wizard.action_refresh()
        self.assertEqual(wizard.row_ids.details['metadata_reliability'], 'CURRENT_METADATA_ONLY')
        wizard.selected_row_id = wizard.row_ids[:1]
        self.reject(wizard.action_copy_history)
        legacy = self.sale()
        move = self.env['stock.move'].create({'product_id': self.product.id, 'uom_id': self.product.uom_id.id,
            'product_uom_qty': 4, 'sale_line_id': legacy.id, 'company_id': self.company.id,
            'location_id': self.warehouse.lot_stock_id.id, 'location_dest_id': self.env.ref('stock.stock_location_customers').id,
            'partner_id': self.partner.id, 'picking_type_id': self.warehouse.out_type_id.id})
        move._action_confirm()
        self.deliver(legacy, legacy=True)
        rows = self.planning(legacy, 'history')._history()
        legacy_row = next(r for r in rows if r['history_line_id'] == move.move_line_ids.id)
        self.assertEqual(legacy_row['details']['packaging_reliability'], 'CURRENT_CONFIGURATION_ESTIMATE')
        self.assertTrue(legacy._confirm_requirement()._baseline()['conflict'])

    def test_p2_t42_explicit_selection(self):
        line = self.confirmed(ceramic_policy='mixed', ceramic_mixed_reason='Blend')
        self.deliver(line)
        lot = self.make_lot(name='SECOND_HISTORY_COMBINATION')
        shade = self.other_shade()
        self.make_metadata(lot_id=lot.id, shade_id=shade.id)
        self.deliver(line, lot=lot)
        wizard = self.planning(self.sale(), 'history', acknowledge_legacy=True)
        wizard.action_refresh()
        self.assertEqual(len(wizard.row_ids), 2)
        self.reject(wizard.action_copy_history)
        wizard.selected_row_id = wizard.row_ids.filtered(lambda r: r.lot_id == lot)
        wizard.action_copy_history()
        self.assertEqual(wizard.sale_line_id.ceramic_shade_id, shade)

    def test_p2_t43_partial_reference(self):
        line = self.confirmed()
        req = line.ceramic_requirement_id
        self.deliver(line)
        self.assertEqual(line.move_ids.ceramic_requirement_id, req)
        self.assertEqual(line.qty_delivered, 4)

    def test_p2_t44_backorder(self):
        line = self.confirmed()
        self.deliver(line)
        open_moves = line.move_ids.filtered(lambda m: m.state not in ('done', 'cancel'))
        self.assertEqual(open_moves.product_uom_qty, 4)
        self.assertEqual(open_moves.ceramic_requirement_id, line.ceramic_requirement_id)
        self.assertTrue(open_moves.picking_id.backorder_id)

    def test_p2_t45_shade_baseline(self):
        line = self.confirmed()
        self.deliver(line)
        baseline = line.ceramic_requirement_id._baseline()
        self.assertTrue(baseline['established'])
        self.assertEqual(baseline['shade_ids'], self.shade.ids)
        self.assertEqual(baseline['calibre_ids'], self.calibre.ids)

    def test_p2_t46_single_baseline(self):
        line = self.confirmed(ceramic_policy='single_lot')
        self.deliver(line)
        lot = self.make_lot(name='SAME_CODES_NEW_LOT')
        self.make_metadata(lot_id=lot.id)
        self.assertEqual(line.ceramic_requirement_id.evaluate_lot(lot)['reason_code'], 'SINGLE_LOT_MISMATCH')

    def test_p2_t47_provisional(self):
        self.add_stock(quantity=8)
        line = self.confirmed()
        line.move_ids._action_assign()
        self.assertFalse(line.ceramic_requirement_id._baseline()['established'])

    def test_p2_t48_history_conflict(self):
        line = self.confirmed(ceramic_policy='single_lot')
        self.deliver(line)
        lot = self.make_lot(name='CONFLICT')
        self.make_metadata(lot_id=lot.id)
        # Contradictory pre-enforcement history is a migration fixture. The
        # authoritative completion guard separately rejects creating it now.
        self.deliver(line, lot=lot, legacy=True)
        self.assertEqual(line.ceramic_requirement_id._baseline()['reason_code'], 'HISTORY_CONFLICT')

    def test_p2_t49_return_traceability(self):
        line = self.confirmed()
        move = self.deliver(line)
        returned = self.returned(move)
        self.assertEqual(returned.origin_returned_move_id, move)
        self.assertEqual(returned.ceramic_requirement_id, line.ceramic_requirement_id)
        self.assertFalse(returned.ceramic_outbound)
        self.assertEqual(len(self.planning(line, 'history')._history()), 1)

    def test_p2_t50_return_quantities(self):
        line = self.confirmed()
        self.returned(self.deliver(line), qty=2)
        row = self.planning(line, 'history')._history()[0]['details']
        self.assertEqual((row['gross_delivered'], row['linked_completed_returns'], row['net_delivered']), (4, 2, 2))

    def test_p2_t51_full_return_baseline(self):
        line = self.confirmed(ceramic_policy='single_lot')
        self.returned(self.deliver(line))
        self.assertEqual(line.ceramic_requirement_id._baseline()['lot_ids'], self.lot.ids)

    def test_p2_t52_restricted_revision(self):
        line = self.confirmed()
        restricted = self.make_user('p2_restricted', 'sales_user')
        restricted.write({'group_ids': [Command.link(self.env.ref('sales_team.group_sale_salesman').id)]})
        req = line.ceramic_requirement_id.with_user(restricted)
        self.reject(lambda: req.read(['snapshot']), AccessError)

    def test_p2_t53_manipulated_wizard(self):
        line = self.confirmed()
        restricted = self.make_user('p2_wizard_intruder', 'sales_user')
        restricted.write({'group_ids': [Command.link(self.env.ref('sales_team.group_sale_salesman').id)]})
        self.reject(lambda: self.env['gt.ceramic.planning'].with_user(restricted).create({'sale_line_id': line.id}), AccessError)
        wizard = self.planning(self.sale())
        wizard.requirement_id = line.ceramic_requirement_id
        self.reject(wizard.action_refresh, AccessError)

    def test_p2_t54_auditor(self):
        line = self.confirmed()
        self.auditor.write({'group_ids': [Command.link(self.env.ref('sales_team.group_sale_salesman_all_leads').id)]})
        line = line.with_user(self.auditor)
        self.assertEqual(line.ceramic_requirement_id.revision, 1)
        self.reject(lambda: line.write({'ceramic_notes': 'Changed'}), AccessError)
        self.reject(lambda: line.write({'product_uom_qty': 12}), AccessError)
        self.reject(lambda: line.ceramic_requirement_id.write({'ceramic_notes': 'Changed'}), AccessError)

    def test_p2_t55_company_history(self):
        line = self.confirmed()
        self.deliver(line)
        restricted = self.make_user('p2_company_b', 'sales_user')
        restricted.write({'company_id': self.other_company.id, 'company_ids': [Command.set(self.other_company.ids)],
                          'group_ids': [Command.link(self.env.ref('sales_team.group_sale_salesman_all_leads').id)]})
        self.reject(lambda: line.with_user(restricted).with_context(allowed_company_ids=self.other_company.ids).ceramic_requirement_id.read(['snapshot']), AccessError)

    def test_p2_t56_revision_rollback(self):
        line = self.confirmed()
        old = line.ceramic_requirement_id
        wizard = self.revise(line, ceramic_notes='New note')
        klass = type(line)
        with patch.object(klass, '_confirm_requirement', side_effect=ValidationError('Forced revision failure')):
            self.reject(wizard.action_apply)
        self.assertEqual(line.ceramic_requirement_id, old)
        self.assertFalse(line.ceramic_notes)
        self.assertEqual(line.move_ids.ceramic_requirement_id, old)
        def fail_move_validation(moves, *args, **kwargs):
            self.assertNotEqual(line.ceramic_requirement_id, old)
            self.assertEqual(moves.ceramic_requirement_id, line.ceramic_requirement_id)
            raise ValidationError('Forced move update failure after new revision and move reference assignment')
        with patch.object(type(self.env['stock.move']), '_validate_fields', fail_move_validation):
            self.reject(wizard.action_apply)
        self.assertEqual(line.ceramic_requirement_id, old)
        self.assertFalse(line.ceramic_notes)
        self.assertEqual(line.move_ids.ceramic_requirement_id, old)
        self.assertEqual(self.env['gt.ceramic.requirement'].search_count([('sale_line_id', '=', line.id)]), 1)

    def test_p2_t57_stale_revision_and_sequence(self):
        line = self.confirmed()
        first = self.revise(line, ceramic_notes='First')
        stale = self.revise(line, ceramic_notes='Stale')
        first.action_apply()
        self.reject(stale.action_apply)
        self.assertEqual(line.ceramic_requirement_id.revision, 2)
        self.assertEqual(self.env['gt.ceramic.requirement'].search([('sale_line_id', '=', line.id)]).mapped('revision'), [2, 1])

    def test_p2_t58_standard_quantity_update(self):
        line = self.confirmed()
        old = line.ceramic_requirement_id
        line.write({'product_uom_qty': 12})
        self.assertEqual(line.ceramic_requirement_id, old)
        self.assertEqual(sum(line.move_ids.filtered(lambda m: m.state != 'cancel').mapped('product_uom_qty')), 12)

    def test_p2_t59_standard_nonceramic_delivery(self):
        product = self.env['product.product'].create({'name': 'Ordinary Delivery', 'is_storable': True})
        self.env['stock.quant']._update_available_quantity(product, self.warehouse.lot_stock_id, 10)
        line = self.sale(product_id=product.id, product_uom_qty=3)
        line.order_id.action_confirm()
        move = line.move_ids
        move._action_assign()
        move.picked = True
        move.picking_id._action_done()
        self.assertEqual(line.qty_delivered, 3)
        self.assertFalse(move.ceramic_requirement_id)

    def test_p2_t60_packaging_regression(self):
        self.assertEqual(self.profile.normalize_quantity(19)['loose_pieces'], 3)
        self.assertAlmostEqual(self.profile.normalize_quantity(19)['area_sqm'], 6.84)
        self.assertEqual(self.confirmed().ceramic_requirement_id.packaging(19)['full_boxes'], 4)

    def test_backend_ui_contracts(self):
        for model, view_id in [('sale.order', 'sale.view_order_form'), ('stock.picking', 'stock.view_picking_form'),
                               ('gt.ceramic.requirement', 'gt_ceramic_dispatch_control.view_requirement_form')]:
            view = self.env[model].with_user(self.sales).get_view(self.env.ref(view_id).id, 'form')
            self.assertIn('ceramic_', view['arch'])
        field = self.env['gt.ceramic.revision.wizard']._fields['reason']
        self.assertTrue(field.required)
        self.assertIn('company_id', self.env['sale.order.line']._fields['ceramic_shade_id'].domain)
        self.assertTrue(self.env.ref('gt_ceramic_dispatch_control.menu_requirements').action)

    def test_revision_keeps_reservations_and_reports_mismatch(self):
        self.add_stock(quantity=12)
        line = self.confirmed()
        line.move_ids._action_assign()
        before = line.move_ids.move_line_ids.read(['lot_id', 'quantity'])
        shade = self.other_shade()
        self.revise(line, ceramic_shade_id=shade.id).action_apply()
        self.assertEqual(before, line.move_ids.move_line_ids.read(['lot_id', 'quantity']))
        self.assertEqual(line.ceramic_requirement_id.evaluate_lot(self.lot)['reason_code'], 'SHADE_MISMATCH')

    def test_snapshot_survives_product_name_change(self):
        line = self.confirmed()
        data = json.loads(line.ceramic_snapshot)
        self.product.write({'name': 'New Display Name', 'default_code': 'NEW-REF'})
        self.assertEqual(json.loads(line.ceramic_snapshot), data)
        self.assertEqual(data['product_name'], 'Ceramic Test Tile')
        unused = self.env['gt.ceramic.shade'].create({'company_id': self.company.id, 'code': 'COMMITTED', 'name': 'Committed'})
        second = self.confirmed(ceramic_shade_id=unused.id)
        self.assertEqual(json.loads(second.ceramic_snapshot)['customer_requirement']['shade_code'], 'COMMITTED')
        self.reject(lambda: unused.with_user(self.manager).write({'code': 'REDEFINED'}))

    def test_archived_selection_and_historical_reference(self):
        line = self.confirmed(ceramic_shade_id=self.shade.id)
        self.shade.active = False
        line.write({'product_uom_qty': 12})
        self.assertEqual(line.ceramic_requirement_id.ceramic_shade_id, self.shade)
        self.reject(lambda: self.sale(ceramic_shade_id=self.shade.id))
        self.shade.active = True
        specific = self.confirmed(ceramic_policy='specific_lot', ceramic_lot_id=self.lot.id)
        self.shade.active = False
        specific.write({'product_uom_qty': 12})
        self.assertEqual(specific.ceramic_requirement_id.ceramic_lot_id, self.lot)

    def test_box_mode_and_raw_defaults(self):
        product = self.env['product.product'].create({'name': 'Box Mode', 'tracking': 'lot', 'is_storable': True})
        self.make_profile(product_id=product.id, stock_mode='box', loose_pieces_allowed=False)
        self.reject(lambda: self.sale(product_id=product.id, product_uom_qty=1.5))
        order = self.env['sale.order'].create({'partner_id': self.partner.id})
        self.reject(lambda: self.env['sale.order.line'].with_context(default_product_id=self.product.id,
            default_order_id=order.id, default_product_uom_qty='4.0000000000000000001').create({}))

    def test_owned_and_external_stock_excluded(self):
        owner = self.env['res.partner'].create({'name': 'Consignment Owner'})
        self.env['stock.quant']._update_available_quantity(self.product, self.warehouse.lot_stock_id, 12, lot_id=self.lot, owner_id=owner)
        self.env['stock.quant']._update_available_quantity(self.product, self.env.ref('stock.stock_location_customers'), 20, lot_id=self.lot)
        self.assertEqual(self.planning(self.sale())._availability(), [])
        self.add_stock(quantity=8)
        line = self.confirmed()
        line.move_ids.restrict_partner_id = owner
        self.reject(lambda: self.planning(line, move_id=line.move_ids.id)._availability())

    def test_summary_quantities_and_packaging(self):
        line = self.confirmed()
        self.returned(self.deliver(line), qty=2)
        moves = line.move_ids
        outbound = moves.filtered(lambda m: m.ceramic_outbound and m.state != 'done')
        summary = outbound.ceramic_summary
        self.assertEqual((summary['gross_delivered'], summary['returned'], summary['net_delivered']), (4, 2, 2))
        self.assertEqual(summary['remaining'], 6)
        self.assertEqual(outbound.ceramic_full_boxes, 1)
        self.assertAlmostEqual(outbound.ceramic_area_sqm, 1.44)

    def test_operator_and_auditor_views(self):
        self.operator.write({'group_ids': [Command.link(self.env.ref('stock.group_stock_user').id)]})
        line = self.confirmed()
        move = line.move_ids.with_user(self.operator)
        self.assertEqual(move.ceramic_summary['ordered'], 8)
        action = move.action_ceramic_availability()
        wizard = self.env['gt.ceramic.planning'].with_user(self.operator).with_context(**action['context']).create({})
        wizard.action_refresh()
        for user in (self.operator, self.auditor, self.inspector, self.dispatch_manager, self.manager):
            user.write({'group_ids': [Command.link(self.env.ref('stock.group_stock_user').id)]})
            view = self.env['stock.picking'].with_user(user).get_view(self.env.ref('stock.view_picking_form').id, 'form')
            self.assertIn('Ceramic Requirements', view['arch'])

    def test_real_other_company_configuration(self):
        self.manager.write({'company_ids': [Command.link(self.other_company.id)]})
        profile = self.make_profile(company_id=self.other_company.id, length_mm=300)
        partner = self.env['res.partner'].create({'name': 'Company B Customer'})
        order = self.env['sale.order'].with_company(self.other_company).create({'partner_id': partner.id, 'company_id': self.other_company.id})
        line = self.env['sale.order.line'].create({'order_id': order.id, 'product_id': self.product.id, 'product_uom_qty': 8})
        self.assertEqual(line.ceramic_profile_id, profile)
        self.assertNotEqual(line.ceramic_profile_id, self.profile)

    def test_two_step_route_propagation(self):
        self.warehouse.delivery_steps = 'pick_ship'
        self.add_stock(quantity=8)
        line = self.confirmed()
        first = line.move_ids
        self.assertFalse(first.ceramic_outbound)
        first._action_assign()
        first.picked = True
        first.picking_id._action_done()
        self.assertGreaterEqual(len(line.move_ids), 2)
        self.assertEqual(line.move_ids.ceramic_requirement_id, line.ceramic_requirement_id)
        self.assertTrue(line.move_ids.filtered(lambda m: not m.ceramic_outbound))

    def test_company_and_move_reference_tampering(self):
        line = self.confirmed()
        self.reject(lambda: line.order_id.write({'company_id': self.other_company.id}))
        self.reject(lambda: line.move_ids.with_context(ceramic_revision=True).write({'ceramic_requirement_id': False}))
        other = self.confirmed()
        self.reject(lambda: self.planning(line, move_id=other.move_ids.id).action_refresh())

    def test_actual_sales_user_confirmation_and_revision(self):
        self.sales.write({'group_ids': [Command.unlink(self.env.ref('stock.group_stock_user').id)]})
        line = self.sale()
        line = line.with_user(self.sales)
        line.order_id.action_confirm()
        wizard = self.env['gt.ceramic.revision.wizard'].with_user(self.sales).create(dict(
            line._requirement_values(), sale_line_id=line.id, reason='Authorized user revision', ceramic_notes='Updated by salesman'))
        wizard.action_apply()
        self.assertEqual(line.ceramic_requirement_id.revision, 2)

    def test_nonceramic_without_ceramic_groups(self):
        user = self.env['res.users'].create({'name': 'Ordinary Sales User', 'login': 'p2_ordinary',
            'company_id': self.company.id, 'company_ids': [Command.set(self.company.ids)],
            'group_ids': [Command.set([self.env.ref('sales_team.group_sale_salesman').id])]})
        product = self.env['product.product'].create({'name': 'Ordinary Product', 'is_storable': True})
        order = self.env['sale.order'].with_user(user).create({'partner_id': self.partner.id, 'user_id': user.id})
        line = self.env['sale.order.line'].with_user(user).create({'order_id': order.id, 'product_id': product.id, 'product_uom_qty': 2.5})
        order.action_confirm()
        self.assertFalse(line.ceramic_controlled)
        self.assertFalse(line.move_ids.ceramic_summary)

    def test_audit_unrelated_move_requirement_fields(self):
        line = self.confirmed(ceramic_shade_id=self.shade.id)
        user = self.make_user('p2_audit_move_reader', 'sales_user')
        user.write({'group_ids': [Command.link(self.env.ref('sales_team.group_sale_salesman').id)]})
        own_move = line.move_ids.with_user(self.sales)
        self.assertEqual(own_move.ceramic_shade_id, self.shade.with_user(self.sales))
        self.assertEqual(own_move.ceramic_summary['ordered'], 8)
        move = line.move_ids.with_user(user)
        move.check_access('read')  # Standard sale_stock allows this broader read.
        self.reject(lambda: move.read(['ceramic_policy', 'ceramic_shade_id', 'ceramic_lot_id']), AccessError)
        self.reject(lambda: move.read(['ceramic_summary']), AccessError)

    def test_audit_ordinary_line_conversion_requires_role(self):
        product = self.env['product.product'].create({'name': 'Convert Ordinary', 'is_storable': True})
        line = self.sale(product_id=product.id)
        self.auditor.write({'group_ids': [Command.link(self.env.ref('sales_team.group_sale_salesman_all_leads').id)]})
        self.reject(lambda: line.with_user(self.auditor).write({'product_id': self.product.id}), AccessError)
        self.auditor.write({'company_ids': [Command.link(self.other_company.id)]})
        context = {'allowed_company_ids': [self.company.id, self.other_company.id]}
        source = self.env['sale.order'].with_company(self.other_company).create({'partner_id': self.partner.id})
        ordinary = self.env['sale.order.line'].create({'order_id': source.id, 'product_id': self.product.id, 'product_uom_qty': 8})
        self.assertFalse(ordinary.ceramic_controlled)
        self.reject(lambda: ordinary.with_user(self.auditor).with_context(**context).write({'order_id': line.order_id.id}), AccessError)
        ceramic = self.sale()
        self.reject(lambda: ceramic.write({'company_id': self.other_company.id}))
        derived = self.sale(company_id=self.other_company.id)
        self.assertEqual(derived.company_id, derived.order_id.company_id)
        self.assertTrue(derived.ceramic_controlled)
        self.reject(lambda: self.sale(company_id=self.other_company.id, product_uom_qty='4.0000000000000000001'))

    def test_audit_note_revision_preserves_archived_codes(self):
        line = self.confirmed(ceramic_shade_id=self.shade.id)
        self.shade.active = False
        self.revise(line, ceramic_notes='Only customer notes changed').action_apply()
        self.assertEqual(line.ceramic_requirement_id.revision, 2)
        self.assertEqual(line.ceramic_requirement_id.ceramic_shade_id, self.shade)

