# Copyright 2026 Golok Technology. License OPL-1.
from odoo import _, api, models
from odoo.exceptions import AccessError
from odoo.orm.domains import Domain


class ConcessionEvidence(models.Model):
    _inherit = 'ir.attachment'

    def _search_res_access(self, operation, domain_operator):
        domain = super()._search_res_access(operation, domain_operator)
        if domain is NotImplemented or self.env.uid == 1:
            return domain
        actor = self.sudo(False)
        model = actor.env['gt.ceramic.concession']
        permitted = Domain.FALSE
        if model.has_access('read'):
            query = model._search(['|', ('requested_by', '=', self.env.uid), ('manager_id', '=', self.env.uid)])
            permitted = Domain('res_id', 'in', query)
        return domain & (Domain('res_model', '!=', model._name) | permitted)

    def _inaccessible_comodel_records(self, model_and_ids, operation):
        yield from super()._inaccessible_comodel_records(model_and_ids, operation)
        ids = model_and_ids.get('gt.ceramic.concession', ())
        if ids and not self.env.su:
            requests = self.env['gt.ceramic.concession'].browse(ids)
            denied = requests.filtered(lambda r: r.requested_by != self.env.user and r.manager_id != self.env.user)
            for record in denied:
                yield 'gt.ceramic.concession', record.id

    def _concession_guard(self, vals=None):
        for attachment in self.filtered(lambda a: a.res_model == 'gt.ceramic.concession' and a.res_id):
            request = self.env['gt.ceramic.concession'].browse(attachment.res_id)
            request.check_access('read')
            request.dispatch_id._lock()
            if request.state != 'draft' or request.requested_by != self.env.user:
                raise AccessError(_('Submitted customer acceptance evidence is immutable.'))
            if vals and set(vals) & {'res_model', 'res_id', 'company_id', 'public', 'access_token'}:
                raise AccessError(_('Customer evidence cannot be reassigned or made public.'))

    @api.model_create_multi
    def create(self, vals_list):
        defaults = self.default_get(['res_model', 'res_id', 'public', 'access_token', 'company_id'])
        cleaned = []
        for vals in vals_list:
            vals = dict(vals)
            if vals.get('res_model', defaults.get('res_model')) == 'gt.ceramic.concession':
                vals = dict(defaults, **vals)
                request = self.env['gt.ceramic.concession'].browse(vals.get('res_id'))
                request.ensure_one()
                request.check_access('read')
                request.dispatch_id._lock()
                if request.state != 'draft' or request.requested_by != self.env.user or vals.get('public') or vals.get('access_token'):
                    raise AccessError(_('Attach private customer evidence to your draft concession only.'))
                if vals.get('company_id') and vals['company_id'] != request.company_id.id:
                    raise AccessError(_('Customer evidence belongs to another company.'))
                vals['company_id'] = request.company_id.id
            cleaned.append(vals)
        return super().create(cleaned)

    def write(self, vals):
        self._concession_guard(vals)
        if vals.get('res_model') == 'gt.ceramic.concession' or ('res_id' in vals and any(a.res_model == 'gt.ceramic.concession' for a in self)):
            raise AccessError(_('Create new private customer evidence instead of reassigning attachments.'))
        return super().write(vals)

    def unlink(self):
        self._concession_guard()
        return super().unlink()


class PackingReport(models.AbstractModel):
    _name = 'report.gt_ceramic_dispatch_control.packing_list'
    _description = 'Authorized Completed Ceramic Packing List'

    @api.model
    def _get_report_values(self, docids, data=None):
        if not isinstance(docids, (list, tuple)) or not docids or any(type(i) is not int or i <= 0 for i in docids):
            raise AccessError(_('Select authorized completed shipment records.'))
        docs = self.env['gt.ceramic.shipment'].browse(docids).exists()
        if len(docs) != len(set(docids)):
            raise AccessError(_('A selected shipment is unavailable.'))
        docs._authorize()
        docs.line_ids.check_access('read')
        docs.content_ids.check_access('read')
        return {'doc_ids': docs.ids, 'doc_model': docs._name, 'docs': docs}


class ReportExecution(models.Model):
    _inherit = 'ir.actions.report'

    def _render_qweb_pdf(self, report_ref, res_ids=None, data=None):
        report = self._get_report(report_ref)
        if report.report_name == 'gt_ceramic_dispatch_control.packing_list':
            self.env['report.gt_ceramic_dispatch_control.packing_list']._get_report_values(res_ids, data)
        return super()._render_qweb_pdf(report_ref, res_ids=res_ids, data=data)

    def _get_rendering_context(self, report, docids, data):
        if report.report_name == 'gt_ceramic_dispatch_control.packing_list':
            self.env['report.gt_ceramic_dispatch_control.packing_list']._get_report_values(docids, data)
        return super()._get_rendering_context(report, docids, data)
