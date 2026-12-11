# Copyright 2026 Golok Technology. License OPL-1.
"""One-call, one-user read cache. Never persisted or used for stock authority."""


class ReadinessCache:
    def __init__(self, env, pickings):
        companies = pickings.company_id.ids
        self.profiles = env['gt.ceramic.profile'].with_context(active_test=False).search([
            ('company_id', 'in', companies), ('product_id', 'in', pickings.move_ids.product_id.ids)])
        self.dispatches = env['gt.ceramic.dispatch'].search([('picking_id', 'in', pickings.ids), ('is_current', '=', True)])
        lots = pickings.move_line_ids.lot_id | self.dispatches.observation_ids.lot_id
        batches = self.dispatches.observation_ids.mapped('batch')
        self.metadata = env['gt.ceramic.lot.profile'].with_context(active_test=False).search([
            ('company_id', 'in', companies), '|', ('lot_id', 'in', lots.ids), ('production_batch', 'in', batches)])
        self.shades = env['gt.ceramic.shade'].with_context(active_test=False).search([('company_id', 'in', companies)])
        self.calibres = env['gt.ceramic.calibre'].with_context(active_test=False).search([('company_id', 'in', companies)])
        self.codes_by_company = {company: {
            'shade': set(self.shades.filtered(lambda r: r.company_id.id == company).mapped('code')),
            'calibre': set(self.calibres.filtered(lambda r: r.company_id.id == company).mapped('code')),
            'batch': set(self.metadata.filtered(lambda r: r.company_id.id == company).mapped('production_batch')),
        } for company in companies}
        self.baselines = self.dispatches.line_ids.requirement_id._baselines()
        self.attachments = env['ir.attachment'].search([('res_model', '=', 'gt.ceramic.dispatch'), ('res_id', 'in', self.dispatches.ids)])
        self.by_picking = {doc.picking_id.id: doc.id for doc in self.dispatches}
