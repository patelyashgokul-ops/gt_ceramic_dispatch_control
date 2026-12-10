# Copyright 2026 Golok Technology. License OPL-1.
import math
from decimal import Decimal, InvalidOperation

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError


def number(env, value, label, *, positive=False, integer=False):
    """Validate before Integer/Float field conversion can truncate input."""
    try:
        numeric = float(value)
        exact = Decimal(str(int(value) if isinstance(value, bool) else value))
    except (ValueError, TypeError, OverflowError, InvalidOperation):
        raise ValidationError(env._('%s must be a finite number.', label)) from None
    if not math.isfinite(numeric) or not exact.is_finite() or exact < 0 or (positive and exact == 0):
        raise ValidationError(env._('%s must be finite and %s.', label, env._('positive') if positive else env._('non-negative')))
    if exact and numeric == 0:
        raise ValidationError(env._('%s is too small to represent safely.', label))
    if integer:
        if exact != exact.to_integral_value():
            raise ValidationError(env._('%s must be a whole number; fractional physical quantities cannot be rounded.', label))
        return int(exact)
    return numeric


class CeramicConfiguration(models.AbstractModel):
    _name = 'gt.ceramic.configuration.mixin'
    _description = 'Ceramic Configuration Authorization'
    _check_company_auto = True

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company, index=True, ondelete='restrict')
    active = fields.Boolean(default=True)

    @api.model
    def default_get(self, field_names):
        # Odoo default_get converts field values before returning them. Validate
        # context and saved user defaults before Integer truncation/Float rounding.
        saved = self.env['ir.default']._get_model_defaults(self._name)
        raw = {name: self.env.context.get('default_' + name, saved.get(name))
               for name in field_names if 'default_' + name in self.env.context or name in saved}
        self._validate_input([raw])
        normalized = {'default_' + name: value for name, value in raw.items()}
        return super(CeramicConfiguration, self.with_context(**normalized)).default_get(field_names)

    def _authorize_configuration(self, company_ids=()):
        if not self.env.su and not self.env.user.has_group('gt_ceramic_dispatch_control.group_configuration_manager'):
            raise AccessError(_('Only a Ceramic Configuration Manager may change ceramic configuration.'))
        if not self.env.su and not set(company_ids).issubset(set(self.env.companies.ids)):
            raise AccessError(_('Select an allowed company before changing its ceramic configuration.'))

    @api.model_create_multi
    def create(self, vals_list):
        vals_list = [dict(vals) for vals in vals_list]
        self._authorize_configuration([v.get('company_id', self.env.company.id) for v in vals_list])
        self._validate_input(vals_list)
        return super().create(vals_list)

    def write(self, vals):
        vals = dict(vals)
        self._authorize_configuration(self.company_id.ids + ([vals['company_id']] if vals.get('company_id') else []))
        self.check_access('write')
        self._validate_input([vals])
        if 'company_id' in vals and any(r.company_id.id != vals['company_id'] for r in self):
            raise ValidationError(_('Company cannot be changed. Create a separate company configuration.'))
        return super().write(vals)

    def unlink(self):
        self._authorize_configuration(self.company_id.ids)
        self.check_access('unlink')
        return super().unlink()

    @api.model
    def _validate_input(self, vals_list):
        return

    def _operational_usage(self, product, company, lot=False):
        """Private existence check, scoped before elevation; no stock data is exposed.

        Configuration managers intentionally do not inherit inventory privileges.
        Include completed history, draft/pending operations and all nonzero quants.
        """
        self.ensure_one()
        self.check_access('read')
        self._authorize_configuration([company.id])
        domain = [('product_id', '=', product.id), ('company_id', '=', company.id)]
        if not lot and self.env['gt.ceramic.requirement'].sudo().search_count(domain, limit=1):
            return True
        if lot:
            domain += [('lot_id', '=', lot.id)]
        if self.env['stock.quant'].sudo().search_count(domain + ['|', ('quantity', '!=', 0), ('reserved_quantity', '!=', 0)], limit=1):
            return True
        model = 'stock.move.line' if lot else 'stock.move'
        return bool(self.env[model].sudo().search_count(domain + [('state', '!=', 'cancel')], limit=1))
