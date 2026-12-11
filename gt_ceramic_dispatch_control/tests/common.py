# Copyright 2026 Golok Technology. License OPL-1.
from odoo import Command
from odoo.tests.common import TransactionCase
from unittest.mock import patch


class CeramicCase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.other_company = cls.env['res.company'].create({'name': 'Ceramic Test Company B'})
        cls.manager = cls.make_user('ceramic_config', 'configuration_manager')
        # Stock access is explicitly assigned, never inherited from ceramic roles.
        cls.stock_manager = cls.make_user('ceramic_classifier', 'configuration_manager')
        cls.stock_manager.write({'group_ids': [Command.link(cls.env.ref('stock.group_stock_user').id)]})
        cls.auditor = cls.make_user('ceramic_auditor', 'auditor')
        cls.operator = cls.make_user('ceramic_operator', 'warehouse_operator')
        cls.sales = cls.make_user('ceramic_sales', 'sales_user')
        cls.inspector = cls.make_user('ceramic_inspector', 'dispatch_inspector')
        cls.dispatch_manager = cls.make_user('ceramic_dispatch_manager', 'dispatch_manager')
        cls.product = cls.env['product.product'].create({'name': 'Ceramic Test Tile', 'default_code': 'GT091-TILE', 'is_storable': True, 'tracking': 'lot', 'uom_id': cls.env.ref('uom.product_uom_unit').id})
        cls.profile = cls.make_profile()
        cls.shade = cls.env['gt.ceramic.shade'].with_user(cls.manager).create({'company_id': cls.company.id, 'code': '  001-a  ', 'name': 'Shade 001-A'})
        cls.calibre = cls.env['gt.ceramic.calibre'].with_user(cls.manager).create({'company_id': cls.company.id, 'code': '  002-c  ', 'name': 'Calibre 002-C'})
        cls.lot = cls.make_lot()

    @classmethod
    def make_user(cls, login, role):
        return cls.env['res.users'].with_context(no_reset_password=True).create({
            'name': login, 'login': login, 'company_id': cls.company.id,
            'company_ids': [Command.set([cls.company.id])],
            'group_ids': [Command.set([cls.env.ref('base.group_user').id,
                                     cls.env.ref('gt_ceramic_dispatch_control.group_' + role).id])],
        })

    @classmethod
    def make_profile(cls, **overrides):
        vals = {'company_id': cls.company.id, 'product_id': cls.product.id, 'length_mm': 600, 'width_mm': 600,
                'pieces_per_box': 4, 'boxes_per_pallet': 40, 'loose_pieces_allowed': True}
        vals.update(overrides)
        return cls.env['gt.ceramic.profile'].with_user(cls.manager).with_context(allowed_company_ids=cls.manager.company_ids.ids).create(vals)

    @classmethod
    def make_lot(cls, **overrides):
        vals = {'name': 'GT091-LOT', 'product_id': cls.product.id, 'company_id': cls.company.id}
        vals.update(overrides)
        return cls.env['stock.lot'].create(vals)

    def make_metadata(self, **overrides):
        vals = {'company_id': self.company.id, 'lot_id': self.lot.id, 'shade_id': self.shade.id,
                'calibre_id': self.calibre.id, 'production_batch': 'BATCH-001'}
        vals.update(overrides)
        return self.env['gt.ceramic.lot.profile'].with_user(self.stock_manager).with_context(allowed_company_ids=self.stock_manager.company_ids.ids).create(vals)

    def add_stock(self, product=None, lot=None, quantity=4):
        product = product or self.product
        location = self.env['stock.warehouse'].search([('company_id', '=', self.company.id)], limit=1).lot_stock_id
        self.env['stock.quant']._update_available_quantity(product, location, quantity, lot_id=lot or self.lot)
        return location

    def verify_stock_picking(self, picking):
        """Enter the independently known normal physical fixture before dispatch.

        This helper is test-only. Application code never copies expected counts
        into observations and never auto-inspects or auto-approves stock.
        """
        for user in (self.operator, self.inspector):
            user.write({'company_ids': [Command.link(picking.company_id.id)],
                        'group_ids': [Command.link(self.env.ref('stock.group_stock_user').id)]})
        scope = {'allowed_company_ids': picking.company_id.ids}
        action = picking.with_user(self.operator).with_context(**scope).action_ceramic_prepare()
        doc = self.env['gt.ceramic.dispatch'].browse(action['res_id']).with_user(self.operator).with_context(**scope)
        doc.inspector_id = self.inspector
        doc.action_start()
        for line in doc.line_ids:
            self.env['gt.ceramic.dispatch.observation'].with_user(self.operator).with_context(**scope).create({
                'dispatch_id': doc.id, 'line_id': line.id, 'product_id': line.product_id.id, 'lot_id': line.lot_id.id,
                'boxes': line.boxes, 'loose': line.loose, 'shade': line.shade, 'calibre': line.calibre, 'batch': line.batch})
        doc.action_submit()
        inspected = doc.with_user(self.inspector)
        for obs in inspected.observation_ids:
            obs.write({'confirm_recount': True, 'inspector_product_id': obs.product_id.id, 'inspector_lot_id': obs.lot_id.id,
                'inspector_boxes': obs.boxes, 'inspector_loose': obs.loose, 'inspector_shade': obs.shade,
                'inspector_calibre': obs.calibre, 'inspector_batch': obs.batch})
        inspected.checklist_ids.write({'result': 'pass'})
        self.assertTrue(inspected.action_verify(), inspected.results)
        return inspected

    def complete_legacy_fixture(self, picking):
        """Seed a pre-enforcement historical operation for legacy-history tests.

        Uses standard Odoo stock accounting with ONLY the test-local enforcement
        probe replaced. No runtime context bypass or application bypass exists.
        New normal dispatch fixtures must use verify_stock_picking instead.
        """
        from ..models.dispatch_authorization import CompletionMove
        with patch.object(CompletionMove, '_ceramic_completion_pickings', return_value=self.env['stock.picking']):
            picking._action_done()
