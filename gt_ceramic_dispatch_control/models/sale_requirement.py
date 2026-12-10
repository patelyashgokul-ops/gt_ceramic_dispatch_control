# Copyright 2026 Golok Technology. License OPL-1.
import json

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, ValidationError

from .common import number
from .requirement import VALUES

INTERNAL = {'ceramic_controlled', 'ceramic_profile_id', 'ceramic_requirement_id', 'ceramic_snapshot'}


class SaleLine(models.Model):
    _name = 'sale.order.line'
    _inherit = ['sale.order.line', 'gt.ceramic.requirement.values']

    ceramic_profile_id = fields.Many2one('gt.ceramic.profile', compute='_compute_ceramic_profile', compute_sudo=False)
    ceramic_controlled = fields.Boolean(compute='_compute_ceramic_profile', compute_sudo=False)
    ceramic_requirement_id = fields.Many2one('gt.ceramic.requirement', readonly=True, copy=False, ondelete='restrict')
    ceramic_snapshot = fields.Text(related='ceramic_requirement_id.snapshot')
    ceramic_packaging = fields.Json(compute='_compute_ceramic_packaging')

    @api.depends('product_id', 'company_id')
    def _compute_ceramic_profile(self):
        # Scoped configuration lookup determines applicability even for ordinary sales users.
        # No quantities/customer data are elevated; normal access applies to displayed profiles.
        profiles = self.env['gt.ceramic.profile'].sudo().with_context(active_test=False).search([
            ('product_id', 'in', self.product_id.ids), ('company_id', 'in', self.company_id.ids)])
        mapping = {(p.product_id.id, p.company_id.id): p for p in profiles}
        for line in self:
            line.ceramic_profile_id = mapping.get((line.product_id.id, line.company_id.id), False)
            line.ceramic_controlled = bool(line.ceramic_profile_id)

    @api.depends('product_uom_qty', 'product_uom_id', 'ceramic_requirement_id', 'ceramic_profile_id')
    def _compute_ceramic_packaging(self):
        for line in self:
            try:
                line.ceramic_packaging = line._quantity_packaging() if line.ceramic_controlled else False
            except ValidationError as exc:
                line.ceramic_packaging = {'configuration_error': str(exc)}

    @api.onchange('product_id', 'company_id')
    def _onchange_ceramic_product(self):
        for line in self:
            if not line.ceramic_requirement_id:
                line.ceramic_lot_id = False
                line.ceramic_previous_line_id = False
                line.ceramic_policy = line.company_id.ceramic_matching_policy or 'shade_calibre'
                line.ceramic_loose_allowed = bool(line.ceramic_profile_id.loose_pieces_allowed)

    def _quantity_packaging(self):
        self.ensure_one()
        if self.ceramic_requirement_id:
            return self.ceramic_requirement_id.packaging(self.product_uom_qty, self.product_uom_id)
        return self.ceramic_profile_id.normalize_quantity(self.product_uom_qty, self.product_uom_id)

    def _authorize_requirements(self):
        self.check_access('write')
        self.order_id.check_access('write')
        if not self.env.su and not (self.env.user.has_group('gt_ceramic_dispatch_control.group_sales_user') or
                                   self.env.user.has_group('gt_ceramic_dispatch_control.group_dispatch_manager')):
            raise AccessError(_('A Ceramic Sales User or Dispatch Manager with sales access is required.'))

    def _validate_requirement(self, *, new_references=()):
        for line in self:
            if line.company_id != line.order_id.company_id:
                raise ValidationError(_('The sales line company must match its Sales Order company.'))
            if line.display_type:
                continue
            if not line.ceramic_controlled:
                if line.ceramic_requirement_id:
                    raise ValidationError(_('The confirmed ceramic profile is missing for this sales company and product.'))
                if any(line[key] for key in ('ceramic_shade_id', 'ceramic_calibre_id', 'ceramic_lot_id', 'ceramic_previous_line_id')):
                    raise ValidationError(_('Ceramic requirements require a company-specific ceramic profile.'))
                continue
            profile = line.ceramic_profile_id
            if not profile.active:
                raise ValidationError(_('Ceramic configuration is archived. Restore it before recording new requirements.'))
            profile._check_configuration()
            if not line.ceramic_policy:
                raise ValidationError(_('Select a supported ceramic matching policy.'))
            packaging = line._quantity_packaging()
            if packaging['loose_pieces'] and not line.ceramic_loose_allowed:
                raise ValidationError(_('This customer requirement prohibits loose pieces.'))
            if line.ceramic_loose_allowed and not profile.loose_pieces_allowed:
                raise ValidationError(_('The packaging profile prohibits loose pieces.'))
            for key in ('ceramic_shade_id', 'ceramic_calibre_id', 'ceramic_lot_id'):
                rec = line[key]
                if rec:
                    rec.check_access('read')
                    if rec.company_id != line.company_id:
                        raise ValidationError(_('Ceramic requirement references must belong to the sales company.'))
                    if key in new_references and 'active' in rec._fields and not rec.active:
                        raise ValidationError(_('Archived master data cannot be selected for new requirements.'))
            if line.ceramic_policy == 'specific_lot' and not line.ceramic_lot_id:
                raise ValidationError(_('Specific-lot policy requires a lot.'))
            if line.ceramic_policy == 'mixed' and not (line.ceramic_mixed_reason or '').strip():
                raise ValidationError(_('Record the business reason for allowing mixed lots.'))
            if line.ceramic_lot_id:
                result = self.env['gt.ceramic.matching']._evaluate(line, line.ceramic_lot_id)
                preserved_archive = (result['reason_code'] == 'ARCHIVED_METADATA' and line.ceramic_requirement_id
                                     and not set(new_references).intersection({'ceramic_lot_id', 'ceramic_shade_id', 'ceramic_calibre_id'}))
                if not result['eligible'] and not preserved_archive:
                    raise ValidationError(result['reason'])
            if line.ceramic_previous_line_id:
                self.env['gt.ceramic.planning']._validate_history_line(line, line.ceramic_previous_line_id)
            revision = line.ceramic_requirement_id
            if revision and (revision.sale_line_id != line or revision.company_id != line.company_id or revision.product_id != line.product_id):
                raise ValidationError(_('Invalid requirement revision reference.'))

    @api.model_create_multi
    def create(self, vals_list):
        defaults = self.default_get(['product_id', 'order_id', 'product_uom_qty'])
        saved = self.env['ir.default']._get_model_defaults(self._name)
        for vals in vals_list:
            if INTERNAL.intersection(vals) or any('default_' + key in self.env.context for key in INTERNAL):
                raise AccessError(_('Ceramic applicability and revision references are server controlled.'))
            product_id = vals.get('product_id', defaults.get('product_id'))
            if product_id:
                # Validate raw values before Float conversion can hide fractions.
                # The standard stored related field is recomputed from the order.
                # Raw input validation must use that trusted source too, before
                # Float conversion; a supplied company_id must not hide control.
                company = self.env['sale.order'].browse(vals.get('order_id', defaults.get('order_id'))).company_id.id
                configured = self.env['gt.ceramic.profile'].sudo().with_context(active_test=False).search_count([
                    ('company_id', '=', company), ('product_id', '=', product_id)], limit=1)
                if configured:
                    if 'ceramic_policy' not in vals and 'default_ceramic_policy' not in self.env.context:
                        vals['ceramic_policy'] = self.env['res.company'].browse(company).ceramic_matching_policy
                    raw = vals.get('product_uom_qty', self.env.context.get('default_product_uom_qty', saved.get('product_uom_qty', defaults.get('product_uom_qty', 1))))
                    number(self.env, raw, _('Ceramic quantity'), integer=True)
        lines = super().create(vals_list)
        for line in lines.filtered('ceramic_controlled'):
            line._authorize_requirements()
        lines._validate_requirement(new_references=VALUES)
        return lines

    def write(self, vals):
        if INTERNAL.intersection(vals):
            raise AccessError(_('Ceramic applicability and revision references are server controlled.'))
        if vals.get('product_id') and self.env['gt.ceramic.profile'].sudo().with_context(active_test=False).search_count([
                ('product_id', '=', vals['product_id']), ('company_id', 'in', self.company_id.ids)], limit=1):
            self._authorize_requirements()
        if vals.get('order_id'):
            target = self.env['sale.order'].browse(vals['order_id'])
            target.check_access('write')
            if self.env['gt.ceramic.profile'].sudo().with_context(active_test=False).search_count([
                    ('product_id', 'in', self.product_id.ids), ('company_id', '=', target.company_id.id)], limit=1):
                self._authorize_requirements()
        if set(VALUES).union({'product_uom_qty', 'product_uom_id', 'product_id'}).intersection(vals) and any(self.mapped('ceramic_controlled')):
            self._authorize_requirements()
        if set(VALUES).intersection(vals):
            self._authorize_requirements()
            if any(line.ceramic_requirement_id for line in self):
                raise ValidationError(_('Use Update Ceramic Requirement for confirmed requirements.'))
        if {'product_id', 'order_id'}.intersection(vals) and any(line.ceramic_requirement_id for line in self):
            raise ValidationError(_('A confirmed ceramic requirement cannot be reassigned.'))
        if 'product_uom_qty' in vals:
            configured = any(self.mapped('ceramic_controlled'))
            if vals.get('product_id'):
                configured |= bool(self.env['gt.ceramic.profile'].sudo().with_context(active_test=False).search_count([
                    ('product_id', '=', vals['product_id']), ('company_id', 'in', self.company_id.ids)], limit=1))
            if configured:
                number(self.env, vals['product_uom_qty'], _('Ceramic quantity'), integer=True)
        result = super().write(vals)
        if set(VALUES).union({'product_id', 'order_id', 'company_id', 'product_uom_qty', 'product_uom_id'}).intersection(vals):
            self._validate_requirement(new_references=set(vals).intersection(VALUES))
        return result

    def _lock_requirement(self):
        self.ensure_one()
        self.env.cr.execute('SELECT id FROM sale_order_line WHERE id = %s FOR UPDATE', [self.id])
        self.invalidate_recordset(['ceramic_requirement_id'])

    def _confirm_requirement(self, reason=False):
        self.ensure_one()
        self._authorize_requirements()
        self._lock_requirement()
        self._validate_requirement(new_references=VALUES if not self.ceramic_requirement_id else ())
        if not self.ceramic_controlled:
            return self.env['gt.ceramic.requirement']
        previous = self.ceramic_requirement_id
        values = self._requirement_values()
        if previous and previous._requirement_values() == values:
            return previous
        snapshot = previous.snapshot if previous else self.ceramic_profile_id.configuration_snapshot()
        data = json.loads(snapshot)
        data['requirement_loose_pieces_allowed'] = self.ceramic_loose_allowed
        data['customer_requirement'] = dict(values,
            shade_code=self.ceramic_shade_id.code or '', shade_name=self.ceramic_shade_id.name or '',
            calibre_code=self.ceramic_calibre_id.code or '', calibre_name=self.ceramic_calibre_id.name or '',
            lot_name=self.ceramic_lot_id.name or '')
        vals = dict(values, company_id=self.company_id.id, sale_id=self.order_id.id, sale_line_id=self.id,
                    product_id=self.product_id.id, partner_id=self.order_id.partner_id.commercial_partner_id.id,
                    profile_id=self.ceramic_profile_id.id, revision=previous.revision + 1 if previous else 1,
                    snapshot=json.dumps(data, sort_keys=True), confirmed_at=fields.Datetime.now(),
                    confirmed_by=self.env.uid, previous_id=previous.id, change_reason=reason)
        model = self.env['gt.ceramic.requirement']
        # Creation ACL is deliberately absent. Authorization and source record access were checked above.
        from .requirement import CeramicRequirement
        revision = super(CeramicRequirement, model.sudo()).create(vals).with_env(self.env)
        super(SaleLine, self).write({'ceramic_requirement_id': revision.id})
        return revision

    def _prepare_procurement_values(self):
        vals = super()._prepare_procurement_values()
        if self.ceramic_controlled:
            revision = self.ceramic_requirement_id or self._confirm_requirement()
            vals['ceramic_requirement_id'] = revision.id
        return vals

    def _planning_action(self, mode, requirement=None):
        self.ensure_one()
        self.check_access('read')
        self.order_id.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Ceramic Planning'),
                'res_model': 'gt.ceramic.planning', 'view_mode': 'form', 'target': 'new',
                'context': {'default_sale_line_id': self.id, 'default_mode': mode,
                            'default_requirement_id': requirement.id if requirement else False}}

    def action_ceramic_availability(self):
        return self._planning_action('availability')

    def action_ceramic_history(self):
        return self._planning_action('history')

    def action_ceramic_revise(self):
        self.ensure_one()
        self._authorize_requirements()
        if not self.ceramic_requirement_id:
            raise ValidationError(_('Confirm the ceramic sales requirement first.'))
        return {'type': 'ir.actions.act_window', 'name': _('Update Ceramic Requirement'),
                'res_model': 'gt.ceramic.revision.wizard', 'view_mode': 'form', 'target': 'new',
                'context': dict({'default_sale_line_id': self.id}, **{'default_' + k: v for k, v in self._requirement_values().items()})}

    def action_ceramic_revisions(self):
        self.ensure_one()
        self.check_access('read')
        return {'type': 'ir.actions.act_window', 'name': _('Requirement Revisions'),
                'res_model': 'gt.ceramic.requirement', 'view_mode': 'list,form', 'domain': [('sale_line_id', '=', self.id)]}


class SaleOrder(models.Model):
    _inherit = 'sale.order'

    def write(self, vals):
        if {'company_id', 'partner_id'}.intersection(vals):
            for order in self:
                if order.order_line.ceramic_requirement_id:
                    if vals.get('company_id', order.company_id.id) != order.company_id.id:
                        raise ValidationError(_('The company of a confirmed ceramic requirement cannot be changed.'))
                    if 'partner_id' in vals and self.env['res.partner'].browse(vals['partner_id']).commercial_partner_id != order.partner_id.commercial_partner_id:
                        raise ValidationError(_('Preserve the commercial customer of confirmed ceramic requirements.'))
        return super().write(vals)

    def _action_confirm(self):
        for line in self.order_line.filtered(lambda l: not l.display_type):
            line._validate_requirement()
            if line.ceramic_controlled:
                line._confirm_requirement()
        return super()._action_confirm()
