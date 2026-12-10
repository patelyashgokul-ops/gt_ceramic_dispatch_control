# Copyright 2026 Golok Technology. License OPL-1.
from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .common import number


class CeramicCode(models.AbstractModel):
    _name = 'gt.ceramic.code.mixin'
    _inherit = 'gt.ceramic.configuration.mixin'
    _description = 'Company Ceramic Manufacturer Code'
    _order = 'code, id'

    code = fields.Char(required=True, index=True)
    name = fields.Char(required=True)
    description = fields.Text()

    @api.model
    def _normalized_values(self, vals):
        vals = dict(vals)
        if 'code' in vals:
            if not isinstance(vals['code'], str) or not vals['code'].strip():
                raise ValidationError(_('A non-empty manufacturer code is required.'))
            vals['code'] = vals['code'].strip().upper()
        return vals

    @api.model_create_multi
    def create(self, vals_list):
        return super().create([self._normalized_values(vals) for vals in vals_list])

    @api.model
    def default_get(self, field_names):
        return self._normalized_values(super().default_get(field_names))

    def _referenced(self):
        self.ensure_one()
        field = 'shade_id' if self._name == 'gt.ceramic.shade' else 'calibre_id'
        classified = self.env['gt.ceramic.lot.profile'].with_context(active_test=False).search_count([(field, '=', self.id)], limit=1)
        # Private existence-only protection: configuration managers may lack sales access.
        confirmed = self.env['gt.ceramic.requirement'].sudo().search_count([
            ('company_id', '=', self.company_id.id), ('ceramic_' + field, '=', self.id)], limit=1)
        return bool(classified or confirmed)

    def write(self, vals):
        self._authorize_configuration(self.company_id.ids)
        self.check_access('write')
        vals = self._normalized_values(vals)
        for rec in self:
            if rec._referenced() and any(key in vals and vals[key] != rec[key] for key in ('code', 'name', 'actual_length_mm', 'actual_width_mm') if key in rec._fields):
                raise ValidationError(_('Referenced manufacturer identities cannot be renamed or resized. Create a new code; the existing code may be archived.'))
        return super().write(vals)

    def unlink(self):
        self._authorize_configuration(self.company_id.ids)
        self.check_access('unlink')
        if any(rec._referenced() for rec in self):
            raise ValidationError(_('Referenced manufacturer codes cannot be deleted. Archive them instead.'))
        return super().unlink()


class CeramicShade(models.Model):
    _name = 'gt.ceramic.shade'
    _inherit = 'gt.ceramic.code.mixin'
    _description = 'Ceramic Shade'
    _company_code_unique = models.Constraint('UNIQUE(company_id, code)', 'Shade code must be unique within each company.')


class CeramicCalibre(models.Model):
    _name = 'gt.ceramic.calibre'
    _inherit = 'gt.ceramic.code.mixin'
    _description = 'Ceramic Calibre'
    actual_length_mm = fields.Float('Actual Length (mm)', digits=(16, 4))
    actual_width_mm = fields.Float('Actual Width (mm)', digits=(16, 4))
    _company_code_unique = models.Constraint('UNIQUE(company_id, code)', 'Calibre code must be unique within each company.')

    @api.model
    def _validate_input(self, vals_list):
        for vals in vals_list:
            for key in ('actual_length_mm', 'actual_width_mm'):
                if key in vals:
                    vals[key] = number(self.env, vals[key], self._fields[key].string)

    @api.constrains('actual_length_mm', 'actual_width_mm')
    def _check_dimensions(self):
        for rec in self:
            rec._validate_input([{'actual_length_mm': rec.actual_length_mm, 'actual_width_mm': rec.actual_width_mm}])
