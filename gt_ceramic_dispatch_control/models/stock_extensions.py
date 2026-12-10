# Copyright 2026 Golok Technology. License OPL-1.
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class ProductProduct(models.Model):
    _inherit = 'product.product'

    def write(self, vals):
        if 'product_tmpl_id' in vals:
            for rec in self:
                if vals['product_tmpl_id'] != rec.product_tmpl_id.id and self.env['gt.ceramic.profile'].sudo().with_context(active_test=False).search_count([('product_id', '=', rec.id)], limit=1):
                    raise ValidationError(_('A configured ceramic variant cannot be reassigned to another product template.'))
        return super().write(vals)


class ProductTemplate(models.Model):
    _inherit = 'product.template'

    def write(self, vals):
        protected = {'uom_id', 'tracking', 'is_storable', 'type', 'company_id'}
        for rec in self:
            changed = any(key in vals and vals[key] != (rec[key].id if key in ('uom_id', 'company_id') else rec[key]) for key in protected)
            if changed:
                # Private existence-only check. All companies including archived
                # profiles matter when protecting a shared product's stock semantics.
                variant_ids = rec.with_context(active_test=False).product_variant_ids.ids
                profiles = self.env['gt.ceramic.profile'].sudo().with_context(active_test=False).search_count([('product_id', 'in', variant_ids)], limit=1)
                if profiles:
                    raise ValidationError(_('This product has ceramic configuration. Its base UoM, tracking, stock type and company cannot be changed. Remove unused ceramic configuration first, or create a new product.'))
        return super().write(vals)


class StockLot(models.Model):
    _inherit = 'stock.lot'

    ceramic_profile_ids = fields.One2many('gt.ceramic.lot.profile', 'lot_id', string='Ceramic Metadata', groups='gt_ceramic_dispatch_control.group_reader')
    ceramic_metadata_status = fields.Selection([('ordinary', 'Not Ceramic'), ('unclassified', 'Ceramic: Metadata Missing'), ('classified', 'Ceramic: Classified')], compute='_compute_ceramic_status', groups='gt_ceramic_dispatch_control.group_reader')

    @api.depends('product_id', 'company_id', 'ceramic_profile_ids.active')
    def _compute_ceramic_status(self):
        for rec in self:
            configured = self.env['gt.ceramic.profile'].search_count([('product_id', '=', rec.product_id.id), ('company_id', '=', rec.company_id.id)], limit=1)
            rec.ceramic_metadata_status = 'classified' if rec.ceramic_profile_ids else ('unclassified' if configured else 'ordinary')

    def write(self, vals):
        protected = {'name', 'product_id', 'company_id'}
        for rec in self:
            if any(key in vals and vals[key] != (rec[key].id if key.endswith('_id') else rec[key]) for key in protected):
                if self.env['gt.ceramic.lot.profile'].sudo().with_context(active_test=False).search_count([('lot_id', '=', rec.id)], limit=1):
                    raise ValidationError(_('This lot has ceramic classification. Preserve its standard lot identity; remove unused classification first or create a new lot.'))
        return super().write(vals)


class Uom(models.Model):
    _inherit = 'uom.uom'

    def write(self, vals):
        unit = self.env.ref('uom.product_uom_unit', raise_if_not_found=False)
        if unit and unit in self and any(key in vals and vals[key] != (unit[key].id if key == 'relative_uom_id' else unit[key]) for key in ('relative_factor', 'relative_uom_id', 'active')):
            if self.env['gt.ceramic.profile'].sudo().with_context(active_test=False).search_count([], limit=1):
                raise ValidationError(_('The standard Units mapping is used by ceramic configuration and cannot be changed.'))
        return super().write(vals)
