# Copyright 2026 Golok Technology. License OPL-1.
from odoo import _, api, fields, models
from odoo.exceptions import AccessError


class ResCompany(models.Model):
    _inherit = 'res.company'

    ceramic_default_loose_pieces = fields.Boolean('Default Loose Pieces Allowed', default=False)
    ceramic_display_area_unit = fields.Selection([('m2', 'Square Metres (m²)'), ('ft2', 'Square Feet (ft²)')], default='m2', required=True)
    ceramic_matching_policy = fields.Selection([
        ('shade_calibre', 'Same Shade and Calibre'), ('single_lot', 'Single Lot'),
        ('specific_lot', 'Specific Lot'), ('mixed', 'Explicit Mixed Lots Allowed'),
    ], default='shade_calibre', required=True, string='Default Dispatch Matching Policy', help='Default for new customer requirements. Confirmed requirements govern dispatch matching.')

    @api.model_create_multi
    def create(self, vals_list):
        if (any(any(key.startswith('ceramic_') for key in vals) for vals in vals_list)
                or any(key.startswith('default_ceramic_') for key in self.env.context)):
            if not self.env.su and not self.env.user.has_group('gt_ceramic_dispatch_control.group_configuration_manager'):
                raise AccessError(_('Only a Ceramic Configuration Manager may supply ceramic company preferences.'))
        return super().create(vals_list)

    def write(self, vals):
        if any(key.startswith('ceramic_') for key in vals):
            if not self.env.su and (not self.env.user.has_group('gt_ceramic_dispatch_control.group_configuration_manager') or not set(self.ids).issubset(set(self.env.companies.ids))):
                raise AccessError(_('Only a Ceramic Configuration Manager in an allowed company may change ceramic settings.'))
        return super().write(vals)


class CeramicCompanySettings(models.TransientModel):
    _name = 'gt.ceramic.company.settings'
    _description = 'Ceramic Company Settings'

    company_id = fields.Many2one('res.company', required=True, default=lambda self: self.env.company)
    new_loose_pieces = fields.Boolean('Default Loose Pieces Allowed')
    new_area_unit = fields.Selection([('m2', 'Square Metres (m²)'), ('ft2', 'Square Feet (ft²)')], required=True, default='m2')

    def action_save(self):
        self.ensure_one()
        self.check_access('write')
        if not self.env.user.has_group('gt_ceramic_dispatch_control.group_configuration_manager') or self.company_id not in self.env.companies:
            raise AccessError(_('Only an authorized configuration manager may save settings for an allowed company.'))
        # Narrow elevation: configuration managers do not receive general company write access.
        self.company_id.sudo().write({'ceramic_default_loose_pieces': self.new_loose_pieces,
                                     'ceramic_display_area_unit': self.new_area_unit,
                                     'ceramic_matching_policy': self.policy})
        return {'type': 'ir.actions.act_window_close'}

    policy = fields.Selection([('shade_calibre', 'Same Shade and Calibre'), ('single_lot', 'Single Lot'), ('specific_lot', 'Specific Lot'), ('mixed', 'Explicit Mixed Lots Allowed')], required=True, default='shade_calibre', string='Default Dispatch Matching Policy')

    @api.model
    def default_get(self, field_names):
        vals = super().default_get(field_names)
        company = self.env['res.company'].browse(vals.get('company_id', self.env.company.id))
        if company not in self.env.companies:
            raise AccessError(_('Select an allowed company.'))
        vals.update(new_loose_pieces=company.ceramic_default_loose_pieces,
                    new_area_unit=company.ceramic_display_area_unit,
                    policy=company.ceramic_matching_policy)
        return {key: value for key, value in vals.items() if key in field_names}

    @api.onchange('company_id')
    def _onchange_company(self):
        self.new_loose_pieces = self.company_id.ceramic_default_loose_pieces
        self.new_area_unit = self.company_id.ceramic_display_area_unit
        self.policy = self.company_id.ceramic_matching_policy
