# Copyright 2026 Golok Technology. License OPL-1.
import json

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare

from .common import number

SQFT_PER_SQM = 10.7639104167


class CeramicProfile(models.Model):
    _name = 'gt.ceramic.profile'
    _inherit = 'gt.ceramic.configuration.mixin'
    _description = 'Ceramic Product Profile'
    _rec_name = 'product_id'

    product_id = fields.Many2one('product.product', required=True, ondelete='restrict', check_company=True,
                                 domain="[('is_storable', '=', True), ('tracking', '=', 'lot'), '|', ('company_id', '=', False), ('company_id', '=', company_id)]")
    length_mm = fields.Float('Tile Length (mm)', required=True, digits=(16, 4))
    width_mm = fields.Float('Tile Width (mm)', required=True, digits=(16, 4))
    thickness_mm = fields.Float('Thickness (mm)', digits=(16, 4))
    pieces_per_box = fields.Integer(required=True, default=1)
    printed_coverage = fields.Float('Printed Coverage per Box (m²)', digits=(16, 8), help='Zero means not supplied; nominal coverage is used.')
    boxes_per_pallet = fields.Integer(required=True, default=1)
    weight_per_box = fields.Float('Weight per Box (kg)', digits=(16, 4))
    grade = fields.Char('Product Grade')
    stock_mode = fields.Selection([('piece', 'One Base Unit = One Piece'), ('box', 'One Base Unit = One Complete Box')], required=True, default='piece')
    loose_pieces_allowed = fields.Boolean(default=lambda self: self.env.company.ceramic_default_loose_pieces)
    notes = fields.Text()
    uom_id = fields.Many2one('uom.uom', related='product_id.uom_id', string='Product Base Unit')
    nominal_area_piece = fields.Float('Nominal Area per Piece (m²)', compute='_compute_areas', digits=(16, 8))
    nominal_area_box = fields.Float('Nominal Area per Box (m²)', compute='_compute_areas', digits=(16, 8))
    effective_area_box = fields.Float('Effective Coverage per Box (m²)', compute='_compute_areas', digits=(16, 8))
    area_box_sqft = fields.Float('Coverage per Box (ft²)', compute='_compute_areas', digits=(16, 8))
    pieces_per_pallet = fields.Integer(compute='_compute_areas')
    area_per_pallet = fields.Float('Coverage per Full Pallet (m²)', compute='_compute_areas', digits=(16, 8))

    _company_product_unique = models.Constraint('UNIQUE(company_id, product_id)', 'A ceramic profile already exists for this company and product variant.')
    _positive_counts = models.Constraint('CHECK(pieces_per_box > 0 AND boxes_per_pallet > 0)', 'Pieces per box and boxes per pallet must be positive integers.')

    @api.model_create_multi
    def create(self, vals_list):
        defaults = self.default_get(['company_id', 'stock_mode'])
        prepared = []
        for original in vals_list:
            vals = dict(original)
            vals.setdefault('company_id', defaults.get('company_id'))
            vals.setdefault('stock_mode', defaults.get('stock_mode', 'piece'))
            prepared.append(vals)
        self._authorize_configuration([vals['company_id'] for vals in prepared])
        for vals in prepared:
            company = self.env['res.company'].browse(vals['company_id'])
            vals.setdefault('loose_pieces_allowed', company.ceramic_default_loose_pieces if vals.get('stock_mode', 'piece') == 'piece' else False)
        return super().create(prepared)

    @api.onchange('company_id', 'stock_mode')
    def _onchange_packaging_defaults(self):
        self.loose_pieces_allowed = self.stock_mode == 'piece' and self.company_id.ceramic_default_loose_pieces

    @api.depends('length_mm', 'width_mm', 'pieces_per_box', 'printed_coverage', 'boxes_per_pallet')
    def _compute_areas(self):
        for rec in self:
            piece = rec.length_mm / 1000 * rec.width_mm / 1000
            nominal = piece * rec.pieces_per_box
            effective = rec.printed_coverage or nominal
            rec.nominal_area_piece = piece
            rec.nominal_area_box = nominal
            rec.effective_area_box = effective
            rec.area_box_sqft = effective * SQFT_PER_SQM
            rec.pieces_per_pallet = rec.pieces_per_box * rec.boxes_per_pallet
            rec.area_per_pallet = effective * rec.boxes_per_pallet

    @api.model
    def _validate_input(self, vals_list):
        for vals in vals_list:
            for key in ('length_mm', 'width_mm', 'thickness_mm', 'printed_coverage', 'weight_per_box', 'pieces_per_box', 'boxes_per_pallet'):
                if key in vals:
                    is_count = key in ('pieces_per_box', 'boxes_per_pallet')
                    value = number(self.env, vals[key], self._fields[key].string,
                                   positive=key in ('length_mm', 'width_mm', 'pieces_per_box', 'boxes_per_pallet'), integer=is_count)
                    if is_count and value > 2 ** 31 - 1:
                        raise ValidationError(_('%s exceeds the supported maximum of 2,147,483,647.', self._fields[key].string))
                    vals[key] = value

    @api.constrains('product_id', 'length_mm', 'width_mm', 'thickness_mm', 'printed_coverage', 'weight_per_box', 'pieces_per_box', 'boxes_per_pallet', 'stock_mode', 'loose_pieces_allowed', 'company_id')
    def _check_configuration(self):
        for rec in self:
            rec._validate_input([{key: rec[key] for key in ('length_mm', 'width_mm', 'thickness_mm', 'printed_coverage', 'weight_per_box', 'pieces_per_box', 'boxes_per_pallet')}])
            if not rec.product_id.is_storable or rec.product_id.tracking != 'lot':
                raise ValidationError(_('Select a storable product tracked by lots. Configure tracking explicitly on the product first.'))
            if rec.product_id.company_id and rec.product_id.company_id != rec.company_id:
                raise ValidationError(_('The product must be shared or belong to the profile company.'))
            # Odoo 20 has factor/relative_uom_id rather than the old UoM category API.
            # Phase 1 deliberately accepts only the canonical Unit as the base UoM.
            if (rec.uom_id != self.env.ref('uom.product_uom_unit') or not rec.uom_id.active
                    or rec.uom_id.relative_uom_id or rec.uom_id.factor != 1.0):
                raise ValidationError(_('Phase 1 supports only the standard Units base UoM. Select explicitly whether each unit represents a piece or a complete box.'))
            if rec.stock_mode == 'box' and rec.loose_pieces_allowed:
                raise ValidationError(_('Box-based stock supports whole boxes only. Disable loose pieces.'))
            number(self.env, rec.effective_area_box, _('Effective coverage per box'), positive=True)
            number(self.env, rec.area_per_pallet, _('Coverage per full pallet'), positive=True)
            number(self.env, rec.area_box_sqft, _('Coverage per box in square feet'), positive=True)

    def write(self, vals):
        self._authorize_configuration(self.company_id.ids)
        self.check_access('write')
        protected = {'product_id', 'pieces_per_box', 'stock_mode', 'length_mm', 'width_mm', 'printed_coverage', 'boxes_per_pallet', 'loose_pieces_allowed', 'active'}
        for rec in self:
            if any(key in vals and vals[key] != (rec[key].id if key == 'product_id' else rec[key]) for key in protected):
                classified = self.env['gt.ceramic.lot.profile'].with_context(active_test=False).search_count([('company_id', '=', rec.company_id.id), ('product_id', '=', rec.product_id.id)], limit=1)
                if classified or rec._operational_usage(rec.product_id, rec.company_id):
                    raise ValidationError(_('Packaging is already used by lots, stock or operations. Keep this profile intact and use a new product variant for new packaging.'))
        return super().write(vals)

    def unlink(self):
        self._authorize_configuration(self.company_id.ids)
        self.check_access('unlink')
        for rec in self:
            if self.env['gt.ceramic.lot.profile'].with_context(active_test=False).search_count([('company_id', '=', rec.company_id.id), ('product_id', '=', rec.product_id.id)], limit=1) or rec._operational_usage(rec.product_id, rec.company_id):
                raise ValidationError(_('Used ceramic profiles cannot be deleted. Preserve the configuration for traceability.'))
        return super().unlink()

    def normalize_quantity(self, quantity, uom=None):
        """Return physical boxes/pieces without changing standard stock quantities.

        Only identical canonical base UoM is supported in Phase 1. Do not let
        Product Unit decimal precision erase fractional physical pieces.
        """
        self.ensure_one()
        self.check_access('read')
        self._check_configuration()
        value = number(self.env, quantity, _('Product quantity'), integer=True)
        unit = self.env['uom.uom'].browse(uom) if isinstance(uom, int) else (uom or self.uom_id)
        if unit != self.uom_id:
            raise ValidationError(_('Only the configured product base UoM is supported for ceramic normalization.'))
        converted = unit._compute_quantity(value, self.uom_id, round=False)
        count = number(self.env, converted, _('Physical quantity'), integer=True)
        if float_compare(converted, count, precision_digits=self.env['decimal.precision'].precision_get('Product Unit')) != 0:
            raise ValidationError(_('The product quantity cannot be represented exactly.'))
        boxes, loose = divmod(count, self.pieces_per_box) if self.stock_mode == 'piece' else (count, 0)
        return self.calculate_packaging(boxes, loose)

    def calculate_packaging(self, full_boxes, loose_pieces=0):
        self.ensure_one()
        self.check_access('read')
        self._check_configuration()
        boxes = number(self.env, full_boxes, _('Full boxes'), integer=True)
        loose = number(self.env, loose_pieces, _('Loose pieces'), integer=True)
        if loose and (not self.loose_pieces_allowed or self.stock_mode == 'box'):
            raise ValidationError(_('Loose pieces are prohibited for this ceramic profile.'))
        if loose >= self.pieces_per_box:
            raise ValidationError(_('Loose pieces must be fewer than pieces per box. Normalize the quantity first.'))
        area = boxes * self.effective_area_box + loose * self.effective_area_box / self.pieces_per_box
        number(self.env, area * SQFT_PER_SQM, _('Total area'))
        pallets, remainder = divmod(boxes, self.boxes_per_pallet)
        return {'full_boxes': boxes, 'loose_pieces': loose, 'total_pieces': boxes * self.pieces_per_box + loose,
                'area_sqm': area, 'area_sqft': area * SQFT_PER_SQM, 'full_pallets': pallets,
                'remaining_boxes': remainder, 'estimated_box_based_pallets': pallets + bool(remainder)}

    def configuration_snapshot(self):
        """Immutable canonical JSON value; later phases must store their own copy."""
        self.ensure_one()
        self.check_access('read')
        self._check_configuration()
        return json.dumps({'schema_version': 1, 'profile_id': self.id, 'product_id': self.product_id.id,
                           'product_name': self.product_id.name, 'product_reference': self.product_id.default_code or '',
                           'company_id': self.company_id.id, 'length_mm': self.length_mm, 'width_mm': self.width_mm,
                           'thickness_mm': self.thickness_mm, 'pieces_per_box': self.pieces_per_box,
                           'effective_coverage_sqm': self.effective_area_box, 'boxes_per_pallet': self.boxes_per_pallet,
                           'stock_mode': self.stock_mode, 'loose_pieces_allowed': self.loose_pieces_allowed,
                           'uom': {'id': self.uom_id.id, 'name': self.uom_id.name, 'factor': self.uom_id.factor,
                                   'relative_uom_id': self.uom_id.relative_uom_id.id or None,
                                   'quantity_precision_digits': self.env['decimal.precision'].precision_get('Product Unit')}},
                          sort_keys=True, allow_nan=False)

    def _normalize_snapshot(self, snapshot, quantity, uom=None):
        """Reuse Phase 1 formulas on scalar confirmed configuration, never current packaging."""
        data = json.loads(snapshot)
        frozen = self.new({
            'product_id': data['product_id'], 'company_id': data['company_id'],
            'length_mm': data['length_mm'], 'width_mm': data['width_mm'],
            'pieces_per_box': data['pieces_per_box'], 'printed_coverage': data['effective_coverage_sqm'],
            'boxes_per_pallet': data['boxes_per_pallet'], 'stock_mode': data['stock_mode'],
            'loose_pieces_allowed': data['loose_pieces_allowed'],
        })
        unit = self.env['uom.uom'].browse(data['uom']['id'])
        if unit.factor != data['uom']['factor'] or (unit.relative_uom_id.id or None) != data['uom']['relative_uom_id']:
            raise ValidationError(_('The confirmed UoM mapping has changed.'))
        return frozen.normalize_quantity(quantity, uom or unit)
