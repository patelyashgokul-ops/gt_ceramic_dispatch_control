# Copyright 2026 Golok Technology. License OPL-1.
from odoo import models


class CeramicViewAccess(models.Model):
    _inherit = 'ir.ui.view'

    def _get_access_groups(self, group_definitions, model_name):
        """Keep additive role buttons without granting standard stock permissions.

        Native nested-access inference looks for a single group implying both
        ceramic and source-record permissions. Users deliberately receive these
        separately. Use top-level read groups for ceramic view architecture only;
        normal ir.access domains still authorize source records and operations.
        """
        if not model_name.startswith('gt.ceramic.'):
            return super()._get_access_groups(group_definitions, model_name)
        access = self.env['ir.access']._get_all_access().get(model_name, ())
        group_ids = [rule.group_id for rule in access if rule.group_id and 'r' in rule.operation]
        return group_definitions.from_ids(group_ids)
