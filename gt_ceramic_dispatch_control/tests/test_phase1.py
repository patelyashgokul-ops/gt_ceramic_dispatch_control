# Copyright 2026 Golok Technology. License OPL-1.
import json
import logging

from lxml import etree
from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import tagged

from .common import CeramicCase


@tagged('post_install', '-at_install')
class TestPhase1(CeramicCase):
    def assert_rejected(self, callback, error=ValidationError):
        if issubclass(error, IntegrityError):
            # Assert the expected PostgreSQL diagnostic as well as the exception.
            # Unexpected SQL errors and all other logger errors remain failures.
            with self.assertLogs('odoo.sql_db', level='ERROR') as captured:
                with self.assertRaises(error), self.cr.savepoint():
                    callback()
            self.assertIn('duplicate key value violates unique constraint', '\n'.join(captured.output))
            logging.getLogger(__name__).info('Verified expected database-backed duplicate rejection: %s', captured.output[-1].splitlines()[-1])
            return
        with self.assertRaises(error), self.cr.savepoint():
            callback()

    def test_p1_t01_install(self):
        module = self.env['ir.module.module'].search([('name', '=', 'gt_ceramic_dispatch_control')])
        self.assertEqual(module.state, 'installed')

    def test_p1_t02_valid_profile(self):
        self.assertEqual(self.profile.product_id, self.product)
        self.assertEqual(self.profile.company_id, self.company)

    def test_p1_t03_duplicate_profile(self):
        self.assert_rejected(lambda: self.make_profile(), IntegrityError)

    def test_p1_t04_shared_product(self):
        self.manager.write({'company_ids': [Command.link(self.other_company.id)]})
        self.other_company.ceramic_default_loose_pieces = True
        p = self.env['gt.ceramic.profile'].with_user(self.manager).with_context(allowed_company_ids=self.manager.company_ids.ids).create({
            'company_id': self.other_company.id, 'product_id': self.product.id, 'length_mm': 600,
            'width_mm': 600, 'pieces_per_box': 6, 'boxes_per_pallet': 40})
        self.assertEqual(p.pieces_per_box, 6)
        self.assertEqual(self.profile.pieces_per_box, 4)
        self.assertTrue(p.loose_pieces_allowed)
        p.stock_mode = 'piece'
        p._onchange_packaging_defaults()
        self.assertTrue(p.loose_pieces_allowed)
        other_product = self.product.copy({'name': 'Context Company Default Tile'})
        context_profile = self.env['gt.ceramic.profile'].with_user(self.manager).with_context(
            allowed_company_ids=self.manager.company_ids.ids, default_company_id=self.other_company.id).create({
                'product_id': other_product.id, 'length_mm': 600, 'width_mm': 600,
                'pieces_per_box': 4, 'boxes_per_pallet': 40})
        self.assertEqual(context_profile.company_id, self.other_company)
        self.assertTrue(context_profile.loose_pieces_allowed)

    def test_p1_t05_dimensions(self):
        for vals in ({'length_mm': 0}, {'width_mm': -1}, {'thickness_mm': -1}):
            self.assert_rejected(lambda: self.profile.write(vals))

    def test_p1_t06_pieces(self):
        for value in (0, -1, 1.5):
            self.assert_rejected(lambda: self.profile.write({'pieces_per_box': value}))

    def test_p1_t07_pallet_boxes(self):
        for value in (0, -1, 1.5):
            self.assert_rejected(lambda: self.profile.write({'boxes_per_pallet': value}))

    def test_p1_t08_nominal_area(self):
        self.assertAlmostEqual(self.profile.nominal_area_piece, .36)
        self.assertAlmostEqual(self.profile.nominal_area_box, 1.44)
        self.assertAlmostEqual(self.profile.area_per_pallet, 57.6)
        self.assertEqual(self.profile.pieces_per_pallet, 160)

    def test_p1_t09_printed_coverage(self):
        self.profile.write({'printed_coverage': 1.42})
        self.assertEqual(self.profile.effective_area_box, 1.42)
        self.assertAlmostEqual(self.profile.normalize_quantity(19)['area_sqm'], 1.42 * 4.75)

    def test_p1_t10_square_feet(self):
        self.assertAlmostEqual(self.profile.area_box_sqft, 1.44 * 10.7639104167)

    def test_p1_t11_piece_box_conversion(self):
        self.assertEqual(self.profile.calculate_packaging(4, 3)['total_pieces'], 19)
        self.profile.write({'stock_mode': 'box', 'loose_pieces_allowed': False})
        result = self.profile.normalize_quantity(19)
        self.assertEqual((result['full_boxes'], result['loose_pieces'], result['total_pieces']), (19, 0, 76))
        self.assert_rejected(lambda: self.profile.normalize_quantity(1.25))
        self.assert_rejected(lambda: self.profile.calculate_packaging(1, 1))

    def test_p1_t12_normalization(self):
        result = self.profile.normalize_quantity(19)
        self.assertEqual((result['full_boxes'], result['loose_pieces']), (4, 3))
        self.assertAlmostEqual(result['area_sqm'], 6.84)
        self.assertEqual(self.profile.normalize_quantity(0)['total_pieces'], 0)

    def test_p1_t13_prohibit_loose(self):
        self.profile.write({'loose_pieces_allowed': False})
        self.assert_rejected(lambda: self.profile.normalize_quantity(19))

    def test_p1_t14_fractional_pieces(self):
        for qty in (1.2, 19.00000001, '19.00000000000000001', -1):
            self.assert_rejected(lambda: self.profile.normalize_quantity(qty))

    def test_p1_t15_pallet_remainders(self):
        result = self.profile.calculate_packaging(81)
        self.assertEqual((result['full_pallets'], result['remaining_boxes']), (2, 1))

    def test_p1_t16_pallet_estimates(self):
        for boxes, loose, expected in ((0, 0, 0), (0, 3, 0), (40, 0, 1), (41, 3, 2)):
            result = self.profile.calculate_packaging(boxes, loose)
            self.assertEqual(result['estimated_box_based_pallets'], expected)
            self.assertNotIn('actual_pallets', result)

    def test_p1_t17_invalid_numbers(self):
        for qty in (float('nan'), float('inf'), -float('inf'), -1, 'invalid'):
            self.assert_rejected(lambda: self.profile.normalize_quantity(qty))
        for field in ('length_mm', 'width_mm', 'printed_coverage', 'weight_per_box', 'thickness_mm', 'pieces_per_box', 'boxes_per_pallet'):
            for value in (float('nan'), float('inf'), -1):
                self.assert_rejected(lambda: self.profile.write({field: value}))
        self.assert_rejected(lambda: self.profile.calculate_packaging(1.2))
        self.assert_rejected(lambda: self.profile.calculate_packaging(1, .5))
        self.assert_rejected(lambda: self.profile.normalize_quantity(1, self.env.ref('uom.product_uom_dozen')))
        product = self.product.copy({'name': 'Unsupported UoM', 'uom_id': self.env.ref('uom.product_uom_dozen').id})
        self.assert_rejected(lambda: self.make_profile(product_id=product.id))
        untracked = self.product.copy({'name': 'Untracked', 'tracking': False})
        self.assert_rejected(lambda: self.make_profile(product_id=untracked.id))
        self.assertFalse(untracked.tracking)

    def test_p1_t18_shade_normalization(self):
        self.assertEqual(self.shade.code, '001-A')
        self.shade.write({'code': '  ab/00-x  '})
        self.assertEqual(self.shade.code, 'AB/00-X')
        self.assert_rejected(lambda: self.shade.write({'code': '  '}))

    def test_p1_t19_duplicate_shade(self):
        self.assert_rejected(lambda: self.env['gt.ceramic.shade'].with_user(self.manager).create({'code': '001-a ', 'name': 'Duplicate'}), IntegrityError)

    def test_p1_t20_calibre_leading_zeros(self):
        self.assertEqual(self.calibre.code, '002-C')
        for value in (-1, float('nan'), float('inf')):
            self.assert_rejected(lambda: self.calibre.write({'actual_length_mm': value}))

    def test_p1_t21_duplicate_calibre(self):
        self.assert_rejected(lambda: self.env['gt.ceramic.calibre'].with_user(self.manager).create({'code': '002-c ', 'name': 'Duplicate'}), IntegrityError)

    def test_p1_t22_codes_other_company(self):
        self.manager.write({'company_ids': [Command.link(self.other_company.id)]})
        for rec in (self.shade, self.calibre):
            new = rec.with_context(allowed_company_ids=[self.company.id, self.other_company.id]).copy({'company_id': self.other_company.id})
            self.assertEqual(new.code, rec.code)

    def test_p1_t23_lot_metadata(self):
        self.assertEqual(self.lot.ceramic_metadata_status, 'unclassified')
        metadata = self.make_metadata()
        self.assertEqual(metadata.product_id, self.product)
        self.assertTrue(metadata.metadata_complete)
        self.lot.invalidate_recordset()
        self.assertEqual(self.lot.ceramic_metadata_status, 'classified')

    def test_p1_t24_invalid_lot_product(self):
        other = self.product.copy({'name': 'Unconfigured Tile'})
        lot = self.make_lot(name='UNCONFIGURED', product_id=other.id)
        self.assert_rejected(lambda: self.make_metadata(lot_id=lot.id))
        self.assert_rejected(lambda: self.make_metadata(product_id=other.id))
        self.assert_rejected(lambda: self.make_metadata(production_batch='  '))
        self.lot.company_id = False
        self.assert_rejected(lambda: self.make_metadata())

    def test_p1_t25_duplicate_lot_profile(self):
        self.make_metadata()
        self.assert_rejected(lambda: self.make_metadata(), IntegrityError)

    def test_p1_t26_cross_company_relations(self):
        self.manager.write({'company_ids': [Command.link(self.other_company.id)]})
        self.stock_manager.write({'company_ids': [Command.link(self.other_company.id)]})
        for field, rec in (('shade_id', self.shade), ('calibre_id', self.calibre)):
            other = rec.with_context(allowed_company_ids=[self.company.id, self.other_company.id]).copy({'company_id': self.other_company.id})
            self.assert_rejected(lambda: self.make_metadata(**{field: other.id}))

    def test_p1_t27_unauthorized_create(self):
        for user in (self.operator, self.sales, self.inspector, self.dispatch_manager, self.auditor):
            for model, vals in [('gt.ceramic.shade', {'name': 'Denied', 'code': 'DENIED'}),
                                ('gt.ceramic.calibre', {'name': 'Denied', 'code': 'DENIED'}),
                                ('gt.ceramic.profile', {'product_id': self.product.id}),
                                ('gt.ceramic.lot.profile', {'lot_id': self.lot.id})]:
                self.assert_rejected(lambda: self.env[model].with_user(user).create(vals), AccessError)

    def test_p1_t28_unauthorized_write_archive_delete(self):
        metadata = self.make_metadata()
        for user in (self.operator, self.sales, self.inspector, self.dispatch_manager):
            for rec in (self.profile, self.shade, self.calibre, metadata):
                for operation in (lambda: rec.with_user(user).write({'active': False}), lambda: rec.with_user(user).unlink()):
                    self.assert_rejected(operation, AccessError)
        self.assert_rejected(lambda: self.company.with_user(self.operator).write({'ceramic_display_area_unit': 'ft2'}), AccessError)

    def test_p1_t29_auditor_read_only(self):
        for rec in (self.profile, self.shade, self.calibre, self.make_metadata()):
            self.assertTrue(rec.with_user(self.auditor).read(['active']))
            self.assert_rejected(lambda: rec.with_user(self.auditor).write({'active': False}), AccessError)
            self.assert_rejected(lambda: rec.with_user(self.auditor).unlink(), AccessError)

    def test_p1_t30_company_boundaries(self):
        other = self.env['gt.ceramic.shade'].create({'company_id': self.other_company.id, 'code': 'B', 'name': 'Other Company'})
        calibre = self.env['gt.ceramic.calibre'].create({'company_id': self.other_company.id, 'code': 'B', 'name': 'Other Company'})
        profile = self.env['gt.ceramic.profile'].create({'company_id': self.other_company.id, 'product_id': self.product.id,
                                                        'length_mm': 600, 'width_mm': 600, 'pieces_per_box': 4, 'boxes_per_pallet': 40})
        lot = self.make_lot(name='COMPANY-B', company_id=self.other_company.id)
        metadata = self.env['gt.ceramic.lot.profile'].create({'company_id': self.other_company.id, 'lot_id': lot.id,
                                                            'shade_id': other.id, 'calibre_id': calibre.id, 'production_batch': 'B'})
        for user in (self.manager, self.auditor, self.operator):
            for record in (other, calibre, profile, metadata):
                rec = record.with_user(user).with_context(allowed_company_ids=[self.company.id])
                self.assertFalse(rec.search([('id', '=', record.id)]))
                self.assert_rejected(lambda: rec.read(['active']), AccessError)
                self.assert_rejected(lambda: rec.write({'active': False}), AccessError)
                self.assert_rejected(lambda: rec.unlink(), AccessError)
        self.assert_rejected(lambda: self.env['gt.ceramic.shade'].with_user(self.manager).create({'company_id': self.other_company.id, 'code': 'DENIED', 'name': 'Denied'}), AccessError)
        self.assert_rejected(lambda: self.shade.write({'company_id': self.other_company.id}), AccessError)
        self.manager.write({'company_ids': [Command.link(self.other_company.id)]})
        self.assert_rejected(lambda: self.shade.with_context(allowed_company_ids=self.manager.company_ids.ids).write({'company_id': self.other_company.id}))

    def test_p1_t31_packaging_history(self):
        self.profile.write({'pieces_per_box': 5})  # permitted before usage
        self.add_stock()
        for vals in ({'pieces_per_box': 4}, {'stock_mode': 'box', 'loose_pieces_allowed': False},
                     {'printed_coverage': 1.5}, {'boxes_per_pallet': 50}, {'active': False}):
            self.assert_rejected(lambda: self.profile.write(vals))
        self.assert_rejected(lambda: self.profile.unlink())
        self.assert_rejected(lambda: self.product.write({'uom_id': self.env.ref('uom.product_uom_dozen').id}))
        self.assert_rejected(lambda: self.product.write({'tracking': False}))
        self.assert_rejected(lambda: self.product.uom_id.write({'relative_factor': 2}))

    def test_p1_t32_lot_history(self):
        metadata = self.make_metadata()
        metadata.write({'production_batch': 'CORRECTED'})
        self.add_stock()
        for vals in ({'production_batch': 'NEW'}, {'active': False}, {'production_line': 'OTHER'}):
            self.assert_rejected(lambda: metadata.write(vals))
        self.assert_rejected(lambda: metadata.unlink())
        self.assert_rejected(lambda: self.lot.write({'name': 'RENAMED'}))

    def test_p1_t33_master_references(self):
        self.make_metadata()
        for rec in (self.shade, self.calibre):
            self.assert_rejected(lambda: rec.unlink())
            self.assert_rejected(lambda: rec.write({'code': 'NEW'}))
            rec.write({'active': False})
            self.assertFalse(rec.active)

    def test_p1_t34_snapshot(self):
        snapshot = self.profile.configuration_snapshot()
        data = json.loads(snapshot)
        self.assertEqual(data['product_id'], self.product.id)
        self.assertEqual(data['product_reference'], 'GT091-TILE')
        self.assertEqual(data['company_id'], self.company.id)
        self.assertEqual(data['pieces_per_box'], 4)
        self.assertEqual(data['stock_mode'], 'piece')
        self.assertAlmostEqual(data['effective_coverage_sqm'], 1.44)
        self.assertEqual(data['uom']['id'], self.product.uom_id.id)
        self.profile.write({'printed_coverage': 1.42})
        self.assertAlmostEqual(json.loads(snapshot)['effective_coverage_sqm'], 1.44)

    def test_p1_t35_ordinary_stock_regression(self):
        ordinary = self.env['product.product'].create({'name': 'Ordinary Stock Product', 'is_storable': True})
        source = self.env['stock.warehouse'].search([('company_id', '=', self.company.id)], limit=1).lot_stock_id
        destination = self.env.ref('stock.stock_location_customers')
        self.env['stock.quant']._update_available_quantity(ordinary, source, 10)
        move = self.env['stock.move'].create({'product_id': ordinary.id, 'product_uom_qty': 3,
                                             'uom_id': ordinary.uom_id.id, 'location_id': source.id,
                                             'location_dest_id': destination.id, 'company_id': self.company.id})
        move._action_confirm()
        move._action_assign()
        move.quantity = 3
        move.picked = True
        move._action_done()
        self.assertEqual(move.state, 'done')
        self.assertEqual(self.env['stock.quant']._get_available_quantity(ordinary, source), 7)
        self.assertFalse(self.env['gt.ceramic.profile'].search([('product_id', '=', ordinary.id)]))

    def test_pending_and_completed_history(self):
        source = self.env['stock.warehouse'].search([('company_id', '=', self.company.id)], limit=1).lot_stock_id
        move = self.env['stock.move'].create({'product_id': self.product.id,
                                             'product_uom_qty': 4, 'uom_id': self.product.uom_id.id,
                                             'location_id': source.id, 'location_dest_id': self.env.ref('stock.stock_location_suppliers').id,
                                             'company_id': self.company.id})
        self.assert_rejected(lambda: self.profile.write({'pieces_per_box': 6}))
        metadata = self.make_metadata()
        self.env['stock.move.line'].create({'move_id': move.id, 'product_id': self.product.id, 'lot_id': self.lot.id,
                                           'quantity': 4, 'uom_id': self.product.uom_id.id,
                                           'location_id': source.id, 'location_dest_id': move.location_dest_id.id,
                                           'company_id': self.company.id})
        self.assert_rejected(lambda: metadata.write({'production_batch': 'OTHER'}))
        self.add_stock()
        move._action_confirm()
        move.quantity = 4
        move.picked = True
        move._action_done()
        self.assertEqual(move.state, 'done')
        # Isolate historical usage from any remaining quant, including customer
        # locations. This fixture-only reset does not alter completed moves.
        self.env['stock.quant'].search([('product_id', '=', self.product.id), ('company_id', '=', self.company.id)]).write({'quantity': 0, 'reserved_quantity': 0})
        self.assertEqual(move.quantity, 4)
        self.assert_rejected(lambda: self.profile.write({'boxes_per_pallet': 20}))
        self.assert_rejected(lambda: metadata.write({'production_batch': 'OTHER'}))

    def test_company_settings_and_role_privileges(self):
        for user in (self.manager, self.auditor, self.operator, self.sales, self.inspector, self.dispatch_manager):
            for group in ('stock.group_stock_user', 'stock.group_stock_manager', 'sales_team.group_sale_salesman', 'base.group_system', 'account.group_account_manager'):
                self.assertFalse(user.has_group(group), (user.login, group))
        wizard = self.env['gt.ceramic.company.settings'].with_user(self.manager).create({'new_loose_pieces': True, 'new_area_unit': 'ft2', 'policy': 'single_lot'})
        wizard.action_save()
        self.assertTrue(self.company.ceramic_default_loose_pieces)
        self.assertEqual(self.company.ceramic_display_area_unit, 'ft2')
        self.assertEqual(self.company.ceramic_matching_policy, 'single_lot')
        defaults = wizard.default_get(['company_id', 'new_loose_pieces', 'new_area_unit', 'policy'])
        self.assertTrue(defaults['new_loose_pieces'])
        self.assertEqual(defaults['new_area_unit'], 'ft2')
        self.assertEqual(defaults['policy'], 'single_lot')
        wizard.new_loose_pieces = False
        wizard._onchange_company()
        self.assertTrue(wizard.new_loose_pieces)
        self.assert_rejected(lambda: self.env['res.company'].with_user(self.operator).create({'name': 'Denied Company', 'ceramic_display_area_unit': 'ft2'}), AccessError)
        standard_admin = self.make_user('ceramic_standard_admin', 'auditor')
        standard_admin.write({'group_ids': [Command.link(self.env.ref('base.group_system').id)]})
        self.assertFalse(standard_admin.has_group('gt_ceramic_dispatch_control.group_configuration_manager'))
        self.assert_rejected(lambda: self.env['res.company'].with_user(standard_admin).with_context(
            default_ceramic_display_area_unit='ft2').create({'name': 'Denied Context Preferences'}), AccessError)
        self.assert_rejected(lambda: wizard.with_user(self.auditor).action_save(), AccessError)
        wizard.company_id = self.other_company
        self.assert_rejected(lambda: wizard.action_save(), AccessError)

    def test_backend_ui_contract(self):
        for user in (self.manager, self.auditor, self.operator, self.sales, self.inspector, self.dispatch_manager):
            visible = self.env['ir.ui.menu'].with_user(user)._visible_menu_ids()
            self.assertIn(self.env.ref('gt_ceramic_dispatch_control.menu_ceramic_root').id, visible)
            self.assertEqual(self.env.ref('gt_ceramic_dispatch_control.menu_company_settings').id in visible, user == self.manager)
            for model in ('profile', 'shade', 'calibre', 'lot.profile'):
                slug = model.replace('.', '_')
                records = self.env['gt.ceramic.' + model].with_user(user)
                for kind in ('list', 'form', 'search'):
                    view = self.env.ref('gt_ceramic_dispatch_control.view_' + slug + '_' + kind)
                    info = records.get_view(view.id, kind)
                    arch = etree.fromstring(info['arch'])
                    self.assertEqual(arch.tag, kind)
                    self.assertTrue(arch.xpath('.//field[@name="company_id"]') or kind == 'search')
                    if kind == 'form':
                        for name in ('product_id', 'shade_id', 'calibre_id', 'lot_id'):
                            if name in records._fields and not records._fields[name].related:
                                self.assertTrue(records._fields[name].required)
                                self.assertTrue(records._fields[name].domain)
                    if kind == 'search':
                        self.assertTrue(arch.xpath('.//filter[@name="archived"]'))
                action = self.env.ref('gt_ceramic_dispatch_control.action_' + slug)
                self.assertEqual(action.res_model, records._name)
                self.assertEqual(action.view_mode, 'list,form')
        self.assert_rejected(lambda: self.env['stock.lot'].with_user(self.operator).get_view(self.env.ref('stock.view_production_lot_form').id, 'form'), AccessError)
        lot_view = self.env['stock.lot'].with_user(self.stock_manager).get_view(self.env.ref('stock.view_production_lot_form').id, 'form')
        self.assertIn('ceramic_metadata_status', lot_view['arch'])
        root = self.env.ref('gt_ceramic_dispatch_control.menu_ceramic_root')
        self.assertTrue(root.active)
        settings = self.env.ref('gt_ceramic_dispatch_control.menu_company_settings')
        self.assertEqual(settings.group_ids, self.env.ref('gt_ceramic_dispatch_control.group_configuration_manager'))

    def test_default_numeric_inputs_are_validated(self):
        for field in ('pieces_per_box', 'boxes_per_pallet'):
            product = self.product.copy({'name': 'Default Numeric Validation Tile'})
            vals = {'product_id': product.id, 'length_mm': 600, 'width_mm': 600,
                    'pieces_per_box': 4, 'boxes_per_pallet': 40}
            vals.pop(field)
            model = self.env['gt.ceramic.profile'].with_user(self.manager).with_context(**{'default_' + field: 4.5})
            self.assert_rejected(lambda: model.create(vals))
            self.assert_rejected(lambda: self.profile.write({field: 2 ** 31}))
        self.assert_rejected(lambda: self.profile.write({'weight_per_box': '-1e-1000'}))

    def test_default_master_codes_are_normalized(self):
        for model in ('gt.ceramic.shade', 'gt.ceramic.calibre'):
            records = self.env[model].with_user(self.manager)
            record = records.with_context(default_code='  000-default/a  ').create({'name': 'Default Manufacturer Code'})
            self.assertEqual(record.code, '000-DEFAULT/A')
            self.assert_rejected(lambda: records.with_context(default_code='   ').create({'name': 'Invalid Default Code'}))
            self.assert_rejected(lambda: records.with_context(default_code='000-default/a').create({'name': 'Duplicate Default Code'}), IntegrityError)

    def test_archived_variants_keep_configuration_protection(self):
        template = self.product.product_tmpl_id
        self.product.active = False
        template.invalidate_recordset(['product_variant_ids'])
        self.assertFalse(template.with_context(active_test=True).product_variant_ids)
        self.assert_rejected(lambda: template.with_context(active_test=True).write({'tracking': False}))
        self.assert_rejected(lambda: template.with_context(active_test=True).write({'uom_id': self.env.ref('uom.product_uom_dozen').id}))
