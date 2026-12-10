# Copyright 2026 Golok Technology. License OPL-1.
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class CeramicLotProfile(models.Model):
    _name = 'gt.ceramic.lot.profile'
    _inherit = 'gt.ceramic.configuration.mixin'
    _description = 'Ceramic Standard Lot Metadata'
    _rec_name = 'lot_id'

    lot_id = fields.Many2one('stock.lot', required=True, ondelete='restrict', check_company=True,
                             domain="[('company_id', '=', company_id)]")
    product_id = fields.Many2one('product.product', related='lot_id.product_id', store=True, index=True)
    shade_id = fields.Many2one('gt.ceramic.shade', required=True, ondelete='restrict', check_company=True,
                               domain="[('company_id', '=', company_id)]")
    calibre_id = fields.Many2one('gt.ceramic.calibre', required=True, ondelete='restrict', check_company=True,
                                 domain="[('company_id', '=', company_id)]")
    production_batch = fields.Char('Manufacturer Production Batch', required=True)
    production_date = fields.Date()
    production_line = fields.Char('Production Line Reference')
    notes = fields.Text()
    metadata_complete = fields.Boolean(compute='_compute_complete', string='Metadata Complete')
    _company_lot_unique = models.Constraint('UNIQUE(company_id, lot_id)', 'A ceramic profile already exists for this company and lot.')

    @api.depends('shade_id', 'calibre_id', 'production_batch')
    def _compute_complete(self):
        for rec in self:
            rec.metadata_complete = bool(rec.shade_id and rec.calibre_id and (rec.production_batch or '').strip())

    @api.model
    def _validate_input(self, vals_list):
        for vals in vals_list:
            if 'product_id' in vals:
                raise ValidationError(_('Product is derived from the standard lot and cannot be supplied independently.'))
            if 'production_batch' in vals and (not isinstance(vals['production_batch'], str) or not vals['production_batch'].strip()):
                raise ValidationError(_('Manufacturer production batch is required.'))

    @api.constrains('lot_id', 'company_id', 'shade_id', 'calibre_id', 'production_batch', 'active')
    def _check_metadata(self):
        for rec in self:
            if not rec.lot_id.company_id or rec.lot_id.company_id != rec.company_id:
                raise ValidationError(_('Use a company-owned standard lot belonging to the metadata company. Shared lots are not supported in Phase 1.'))
            if rec.shade_id.company_id != rec.company_id or rec.calibre_id.company_id != rec.company_id:
                raise ValidationError(_('Shade and calibre must belong to the lot profile company.'))
            profile = self.env['gt.ceramic.profile'].search([('company_id', '=', rec.company_id.id), ('product_id', '=', rec.product_id.id)], limit=1)
            if not profile:
                raise ValidationError(_('Configure an active ceramic product profile in this company before classifying its lot.'))
            if not (rec.production_batch or '').strip():
                raise ValidationError(_('Manufacturer production batch is required.'))

    def write(self, vals):
        self._authorize_configuration(self.company_id.ids)
        self.check_access('write')
        protected = {'lot_id', 'shade_id', 'calibre_id', 'production_batch', 'production_date', 'production_line', 'active'}
        for rec in self:
            if any(key in vals and vals[key] != (rec[key].id if key.endswith('_id') else rec[key]) for key in protected):
                if rec._operational_usage(rec.product_id, rec.company_id, rec.lot_id):
                    raise ValidationError(_('This lot has stock or operation history. Preserve its ceramic identity; use a new lot for a different classification.'))
        return super().write(vals)

    def unlink(self):
        for rec in self:
            if rec._operational_usage(rec.product_id, rec.company_id, rec.lot_id):
                raise ValidationError(_('Used ceramic lot metadata cannot be deleted. Preserve it for traceability.'))
        return super().unlink()
