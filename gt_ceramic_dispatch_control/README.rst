Ceramic Dispatch Control — Phase 1
==================================

Copyright 2026 Golok Technology. OPL-1. Support: patelyash.gokul@gmail.com

This phase implements company-specific product packaging configuration, shade
and calibre masters, classification of standard stock lots, calculation services
and company preferences. It does not enforce dispatch matching or block delivery
completion. No operational demonstration records are installed.

Configuration workflow
----------------------

Assign Ceramic Configuration Manager explicitly. Ceramic roles grant internal
user access and ceramic record permissions only. Standard inventory/sales roles
must be assigned separately when users need the underlying stock/sales records.
In particular, lot classification requires standard stock.lot access. Auditors
and other ceramic roles can read ceramic configuration, but cannot change it.
Odoo group permissions remain additive; do not assign configuration manager to
an auditor who must remain read-only.

Use a storable product variant tracked by lots, with the standard Units base UoM.
Select explicitly whether one product unit represents one physical piece or one
complete box. No tracking or stock settings are changed automatically. Other UoM
mappings and conversions are rejected in Phase 1. The standard Units mapping
must be active, have no parent, and have factor one. Translated names are never
used to infer physical meaning. Box mode supports whole boxes only.

Create one ceramic product profile per company and product variant. Shared
products can have distinct profiles in different companies. Zero printed
coverage means not supplied: nominal dimensions determine coverage. Positive
printed coverage is authoritative. Optional dimensions/weight use zero for
unspecified values. Length/width and packaging counts must be positive; counts
and physical quantities must be integral. Non-finite inputs are rejected before
field conversion. Physical differences are never silently rounded away.

Create company-scoped shade and calibre codes. Codes are trimmed and uppercased
deterministically, preserving leading zeros and internal punctuation/spacing.
There is no automatic code merging or compatibility inference.

Create a standard company-owned stock lot, then classify it with shade, calibre
and the manufacturer's batch reference. The product is derived from the lot.
Shared stock lots are deliberately rejected; use a company-owned lot for safe
isolation. Existing ceramic lots without classification show "Metadata Missing"
on their standard lot form. Ordinary products need no ceramic metadata.

Historical safety
-----------------

Product packaging corrections are permitted before classified lots, nonzero
stock/reservations or non-cancelled stock operations exist. Once any of these
exist, protected packaging fields, identity and archive changes are rejected.
Product template/UoM/tracking/company changes are blocked while any ceramic
profile exists, including archived profiles and profiles in other companies.
Remove unused configuration first to correct product mapping, or create a new
variant for changed packaging. Completed transactions are never rewritten.

Lot metadata corrections and deletion are permitted before lot stock or
non-cancelled move lines exist. Afterwards classification and archival are
protected. Notes remain editable. A classified standard lot cannot be renamed
or reassigned until its unused classification is removed. Referenced shade and
calibre identities cannot be renamed/resized/deleted, but may be archived.
Company ownership cannot be reassigned on any ceramic configuration record.

These policies are deliberately conservative. Cancelled operations alone do
not freeze configuration. A stock move in draft is already pending usage.
Completed stock move history protects packaging even when on-hand stock is zero.

Calculation API
---------------

``profile.normalize_quantity(quantity, uom=None)`` returns physical full boxes,
loose pieces, total pieces, m²/ft², full box-based pallets, remaining boxes and
``estimated_box_based_pallets``. Only the configured base UoM is accepted.
``profile.calculate_packaging(full_boxes, loose_pieces=0)`` accepts already
normalized physical counts. Loose pieces must be fewer than pieces per box.
Pallet estimates use boxes only. Loose pieces do not add an estimated pallet.
No actual physical pallet count is returned or persisted.

``profile.configuration_snapshot()`` returns immutable canonical JSON containing
the product/reference, company, dimensions, pieces per box, effective coverage,
boxes per pallet, stock mode, loose-piece rule and verified UoM metadata. Later
phases must store their own snapshot value on documents; this phase creates no
historical dispatch documents. Area calculations are informational and never
change standard inventory quantities.

Company settings
----------------

Ceramic Dispatch / Configuration / Settings changes defaults for the selected
allowed company. The narrow save method validates the configuration role and
company before elevated writes of only the three ceramic preference fields.
No general company write privilege or bypass switch is granted. Existing
profiles are not retroactively changed. Matching policy is a preference for
later phases and has no delivery enforcement in Phase 1.

Verification and scope
----------------------

Permanent tests live under tests/ and are discovered by Odoo. Disposable runners,
credentials-bearing ignored configuration, logs and reports live under .test/.
See .test/README.md and .test/PHASE1_REPORT.md for executed results. Backend view
architecture/metadata verification is distinct from visual rendering; no screen,
mouse, keyboard or interactive browser is used for verification.

Dependencies are base, mail, stock and sale_stock, all Community modules under
LGPL-3 in the verified installation. sale_stock establishes the requested
standard sales/stock foundation; no sales workflow is implemented here. The
addon contains original extension code under OPL-1 and does not copy or modify
Odoo core or vendor sources. There is no Enterprise, OCA or external Python
runtime dependency. Tests use the environment's existing PostgreSQL/XML drivers.

Deferred to later phases: order requirements, reservation policies, dispatch
documents, loading and physical pallet reconciliation, mismatches, approvals,
final validation gate, dashboards, packing-list PDF, barcode/manufacturing
integration, portal and release packaging. Stop after Phase 1.
