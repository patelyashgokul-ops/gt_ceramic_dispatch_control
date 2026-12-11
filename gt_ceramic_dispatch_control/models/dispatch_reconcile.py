# Copyright 2026 Golok Technology. License OPL-1.
import json
from collections import defaultdict
from odoo import fields, models
from .readiness_cache import ReadinessCache


class Reconciliation(models.AbstractModel):
    _name = 'gt.ceramic.reconciliation'
    _description = 'Deterministic Physical Dispatch Reconciliation'

    def _reconcile(self, doc, readonly=False):
        doc.ensure_one()
        doc._authorize()
        results = []
        timestamp = str(fields.Datetime.now())

        def issue(code, record, expected=None, observed=None, explanation=None, requirement=None, severity='error'):
            results.append({'code': code, 'explanation': explanation or code.replace('_', ' ').capitalize(),
                'severity': severity,
                'model': record._name, 'record_ids': record.ids, 'expected': expected, 'observed': observed,
                'difference': observed - expected if isinstance(expected, (int, float)) and isinstance(observed, (int, float)) else None,
                'requirement_id': requirement.id if requirement else False, 'at': timestamp})

        if not (doc._current_freshness() if readonly else doc.check_freshness()):
            issue('STALE_DELIVERY_DATA', doc)
            return results
        obs = doc.observation_ids.sorted('id')
        lines = doc.line_ids.sorted('id')
        seen_identifiers, seen_packages = set(), set()
        for pallet in doc.pallet_ids.sorted('id'):
            if pallet.identifier in seen_identifiers:
                issue('DUPLICATE_PALLET', pallet, 'One physical identifier', pallet.identifier)
            if pallet.package_id and pallet.package_id.id in seen_packages:
                issue('DUPLICATE_PACKAGE', pallet, 'One association per standard package', pallet.package_id.id)
            seen_identifiers.add(pallet.identifier)
            if pallet.package_id:
                seen_packages.add(pallet.package_id.id)
        reqs = lines.requirement_id
        cache = self.env.context.get('_gt_ceramic_batch')
        baselines = cache.baselines if isinstance(cache, ReadinessCache) else reqs._baselines()
        metadata = (cache.metadata.filtered(lambda m: m.company_id == doc.company_id and m.lot_id in lines.lot_id)
            if isinstance(cache, ReadinessCache) else self.env['gt.ceramic.lot.profile'].with_context(active_test=False).search([
            ('company_id', '=', doc.company_id.id), ('lot_id', 'in', lines.lot_id.ids)]))
        by_lot = {r.lot_id.id: r for r in metadata}
        if isinstance(cache, ReadinessCache):
            known_codes = cache.codes_by_company[doc.company_id.id]
        else:
            known_codes = {
            'shade': set(self.env['gt.ceramic.shade'].with_context(active_test=False).search([
                ('company_id', '=', doc.company_id.id), ('code', 'in', obs.mapped('shade'))]).mapped('code')),
            'calibre': set(self.env['gt.ceramic.calibre'].with_context(active_test=False).search([
                ('company_id', '=', doc.company_id.id), ('code', 'in', obs.mapped('calibre'))]).mapped('code')),
            'batch': set(self.env['gt.ceramic.lot.profile'].with_context(active_test=False).search([
                ('company_id', '=', doc.company_id.id), ('production_batch', 'in', obs.mapped('batch'))]).mapped('production_batch')),
            }
        by_line = defaultdict(lambda: self.env['gt.ceramic.dispatch.observation'])
        for observation in obs:
            line = observation.line_id
            if observation.company_id != doc.company_id:
                issue('UNSUPPORTED_CONFIGURATION', observation, doc.company_id.id, observation.company_id.id)
            if not line or observation.product_id != line.product_id:
                issue('UNEXPECTED_PRODUCT' if observation.product_id not in lines.product_id else 'UNEXPECTED_LOT', observation,
                      lines.product_id.ids, observation.product_id.id)
            else:
                by_line[line.id] |= observation
                if observation.lot_id != line.lot_id or observation.raw_lot:
                    issue('UNEXPECTED_LOT', observation, line.lot_id.id, observation.raw_lot or observation.lot_id.id, requirement=line.requirement_id)
                for field, code in [('shade', 'OBSERVED_SHADE_MISMATCH'), ('calibre', 'OBSERVED_CALIBRE_MISMATCH'), ('batch', 'OBSERVED_BATCH_MISMATCH')]:
                    value = observation[field]
                    if not value:
                        issue('MISSING_OBSERVED_METADATA', observation, line[field], value, requirement=line.requirement_id)
                    elif value != line[field]:
                        issue(code, observation, line[field], value, requirement=line.requirement_id)
                        if value not in known_codes[field]:
                            issue('UNKNOWN_OBSERVED_CODE', observation, line[field], value, requirement=line.requirement_id)
            if not observation.packaging_snapshot or observation.raw_product:
                issue('UNSUPPORTED_CONFIGURATION', observation, explanation='Unresolved observation has no trusted confirmed packaging mapping.')
            if not observation.reviewed_by:
                issue('UNVERIFIED_OBSERVATION', observation)
            elif any(observation[a] != observation[b] for a, b in (
                ('boxes', 'inspector_boxes'), ('loose', 'inspector_loose'), ('shade', 'inspector_shade'),
                ('calibre', 'inspector_calibre'), ('batch', 'inspector_batch'),
                ('product_id', 'inspector_product_id'), ('lot_id', 'inspector_lot_id'))):
                issue('OPERATOR_INSPECTOR_DIFFERENCE', observation,
                    [observation.boxes, observation.loose, observation.shade, observation.calibre, observation.batch],
                    [observation.inspector_boxes, observation.inspector_loose, observation.inspector_shade, observation.inspector_calibre, observation.inspector_batch])
            if doc.require_pallets and not observation.pallet_id:
                issue('REQUIRED_PALLET_MISSING', observation)
        for line in lines:
            req = line.requirement_id
            meta = by_lot.get(line.lot_id.id, self.env['gt.ceramic.lot.profile'])
            match = self.env['gt.ceramic.matching']._evaluate(req, line.lot_id, baselines[req.id], meta)
            # The advisory matcher returns its first reason. Final inspection
            # must still enforce independent lot constraints behind that reason.
            if req.ceramic_lot_id and line.lot_id != req.ceramic_lot_id:
                issue('REQUIRED_LOT_MISMATCH', line, req.ceramic_lot_id.id, line.lot_id.id, requirement=req)
            elif req.ceramic_policy == 'single_lot' and baselines[req.id].get('established') and line.lot_id.id not in baselines[req.id].get('lot_ids', []):
                issue('SINGLE_LOT_MISMATCH', line, baselines[req.id].get('lot_ids'), line.lot_id.id, requirement=req)
            if not match['eligible']:
                code = {'SHADE_MISMATCH': 'OBSERVED_SHADE_MISMATCH', 'CALIBRE_MISMATCH': 'OBSERVED_CALIBRE_MISMATCH',
                        'MISSING_LOT_METADATA': 'MISSING_CERAMIC_METADATA'}.get(match['reason_code'], 'UNSUPPORTED_CONFIGURATION')
                expected, observed = None, None
                if match['reason_code'] in ('SHADE_MISMATCH', 'CALIBRE_MISMATCH'):
                    dimension = 'shade' if match['reason_code'] == 'SHADE_MISMATCH' else 'calibre'
                    required = req['ceramic_' + dimension + '_id']
                    if not required:
                        required = self.env['gt.ceramic.' + dimension].browse(
                            (baselines[req.id].get(dimension + '_ids') or [False])[0])
                    expected, observed = required.code, meta[dimension + '_id'].code
                issue(code, line, expected, observed, explanation=match['reason'], requirement=req)
                if match['reason_code'] in ('SHADE_MISMATCH', 'CALIBRE_MISMATCH'):
                    results[-1]['concession_eligible'] = True
                # A shipment can deviate in both dimensions. Do not hide the
                # second deviation behind the matching service's first reason.
                if match['reason_code'] == 'SHADE_MISMATCH':
                    required = req.ceramic_calibre_id.id or (baselines[req.id].get('calibre_ids') or [False])[0]
                    if meta and required and meta.calibre_id.id != required:
                        issue('OBSERVED_CALIBRE_MISMATCH', line,
                            self.env['gt.ceramic.calibre'].browse(required).code, meta.calibre_id.code, requirement=req)
                        results[-1]['concession_eligible'] = True
            actual = by_line[line.id].filtered(lambda o: o.lot_id == line.lot_id and not o.raw_lot)
            if not actual:
                issue('MISSING_EXPECTED_LOT', line, line.lot_id.id, False, requirement=req)
            qty = sum(actual.mapped('quantity'))
            if qty != line.quantity:
                issue('QUANTITY_SHORTAGE' if qty < line.quantity else 'QUANTITY_OVERAGE', line, line.quantity, qty, requirement=req)
            for key, code in [('boxes', 'BOX_QUANTITY_MISMATCH'), ('loose', 'LOOSE_PIECE_MISMATCH')]:
                total = sum(actual.mapped(key))
                if total != line[key]:
                    issue(code, line, line[key], total, requirement=req)
        # Current picking scope is authoritative, never the package's warehouse quants.
        for pallet in doc.pallet_ids.sorted('id'):
            contents = pallet.observation_ids
            if not contents:
                issue('PALLET_CONTENT_MISMATCH', pallet, explanation='Identified physical pallet has no recorded contents.')
            if len(contents.product_id) == 1 and contents and all(contents.mapped('packaging_snapshot')):
                capacities = {json.loads(o.packaging_snapshot)['boxes_per_pallet'] for o in contents}
                if len(capacities) == 1 and sum(contents.mapped('boxes')) > next(iter(capacities)):
                    issue('PALLET_CAPACITY_EXCEEDED', pallet, next(iter(capacities)), sum(contents.mapped('boxes')))
            elif len(contents.product_id) > 1:
                issue('UNSUPPORTED_CONFIGURATION', pallet, explanation='Mixed-product pallet capacity requires an applicable trusted capacity rule; capacity is not evaluated.', severity='warning')
            if pallet.package_id:
                package = pallet.package_id
                if package.parent_package_id or package.child_package_ids or package.package_dest_id or package.child_package_dest_ids:
                    issue('UNSUPPORTED_CONFIGURATION', pallet, explanation='Nested package layout requires manual review.')
                key = 'package_id' if pallet.package_role == 'source' else 'result_package_id'
                operations = doc.picking_id.move_line_ids.filtered(lambda ml: ml[key] == package and ml.picked
                    and ml.quantity > 0 and ml.move_id in lines.move_id)
                expected = defaultdict(float)
                actual = defaultdict(float)
                for ml in operations:
                    expected[(ml.product_id.id, ml.lot_id.id)] += ml.uom_id._compute_quantity(ml.quantity, ml.product_id.uom_id, round=False)
                for o in contents:
                    actual[(o.product_id.id, o.lot_id.id)] += o.quantity
                if dict(expected) != dict(actual):
                    issue('PALLET_CONTENT_MISMATCH', pallet, {str(k): v for k, v in expected.items()}, {str(k): v for k, v in actual.items()})
        # Cross-bucket matching policies must also hold within this physical shipment.
        for req in reqs:
            selected = lines.filtered(lambda l: l.requirement_id == req)
            if req.ceramic_policy in ('single_lot', 'specific_lot') and len(selected.lot_id) != 1:
                issue('UNEXPECTED_LOT', selected, 'One compatible lot', selected.lot_id.ids, requirement=req)
            if req.ceramic_policy == 'shade_calibre' and (len(set(selected.mapped('shade'))) != 1 or len(set(selected.mapped('calibre'))) != 1):
                issue('MISSING_CERAMIC_METADATA', selected, explanation='Prepared lots do not share a compatible shade and calibre.', requirement=req)
        for check in doc.checklist_ids.sorted('id'):
            if check.mandatory and (check.result == 'pending' or not check.checked_by):
                issue('CHECKLIST_INCOMPLETE', check)
            elif check.result == 'fail' and check.critical:
                issue('CHECKLIST_FAILED', check)
        return results
