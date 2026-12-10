Ceramic Dispatch Control — Phase 2
==================================

Copyright 2026 Golok Technology. OPL-1. Support: patelyash.gokul@gmail.com

This addon implements company-specific packaging, shade/calibre masters, lot
classification, sales requirements, immutable requirement revisions, advisory lot
availability and previous customer delivery matching. It does not block delivery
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
sales confirmation stores its own snapshot on each requirement revision. No
verified historical dispatch snapshots are created. Area calculations never
change standard inventory quantities.

Company settings
----------------

Ceramic Dispatch / Configuration / Settings changes defaults for the selected
allowed company. The narrow save method validates the configuration role and
company before elevated writes of only the three ceramic preference fields.
No general company write privilege or bypass switch is granted. Existing
profiles are not retroactively changed. Matching policy defaults apply to new
ceramic sales requirements; Phase 2 provides advisory matching without a final
delivery enforcement gate.

Verification and scope
----------------------

Permanent tests live under tests/ and are discovered by Odoo. Disposable runners,
credentials-bearing ignored configuration, logs and reports live under .test/.
See .test/README.md and .test/PHASE1_REPORT.md for executed results. Backend view
architecture/metadata verification is distinct from visual rendering; no screen,
mouse, keyboard or interactive browser is used for verification.

Dependencies are base, mail, stock and sale_stock, all Community modules under
LGPL-3 in the verified installation. sale_stock establishes the requested
standard sales/stock foundation and supported procurement extension points. The
addon contains original extension code under OPL-1 and does not copy or modify
Odoo core or vendor sources. There is no Enterprise, OCA or external Python
runtime dependency. Tests use the environment's existing PostgreSQL/XML drivers.

Deferred to later phases: reservation policies, dispatch
documents, loading and physical pallet reconciliation, mismatches, approvals,
final validation gate, dashboards, packing-list PDF, barcode/manufacturing
integration, portal and release packaging. Development stops after Phase 2.

Sales requirements and revisions
--------------------------------

Configure a company-specific ceramic profile before entering ceramic orders.
Assign Ceramic Sales User plus the appropriate standard Sales role. Select
Same Shade and Calibre, Single Lot, Specific Lot, or Explicit Mixed Lots Allowed.
Specific Lot requires a valid company/product lot. Mixed Lots requires a business
reason and retains any explicitly specified shade/calibre/lot constraints.
Quantities must use the configured base UoM and whole physical pieces/boxes;
loose pieces require both packaging and customer permission.

The order-line form exposes detailed requirements and packaging information.
Order-line actions open Ceramic Lots, Previous Deliveries, Update Requirement,
and Revisions. Confirmation validates configuration and records a trusted
packaging/customer-requirement snapshot before standard procurement. Shortages
do not prohibit recording valid future requirements. Applicability is derived
from configuration and cannot be disabled through a writable Boolean.

Confirmed requirements are immutable. Use Update Requirement, inspect the old
and proposed values, changed fields, open moves/reservations and completed
deliveries, and supply a reason. Before any completed customer shipment, a
meaningful change creates a new revision and updates open move references in
one transaction. Reserved lots stay unchanged and must be reviewed for matching.
After a completed shipment, changes are conservatively rejected pending the
future concession workflow. Standard supported quantity changes retain their
requirement revision. Cancellation and ordinary product workflows stay standard.

Delivery and planning behavior
------------------------------

Delivery Orders show each move/revision separately with required codes, demand,
gross/net delivered, linked completed returns, remaining requirement, boxes,
loose pieces, m²/ft² and estimated box-based pallets. Open the row for its full
summary and matching baseline. Internal stages retain traceability but are not
customer dispatches. Partial deliveries, backorders and returns use standard
Odoo move copying; no custom stock moves are generated.

Availability reads standard quants in the selected warehouse/internal source
and its internal child locations. It excludes other companies, other warehouse
branches and consignment ownership. On-hand, reserved, free and reliably
identifiable current-revision reservations are shown separately.
For an explicitly owner-restricted delivery, this planner returns a clear
unsupported-scope message; use standard owner-specific inventory information.
Company-owned stock is not offered as inventory for that owner-specific move.
Free stock
plus own reservations is compared to demand; a shortage remains separate from
metadata eligibility. Picked/manual quantities are conservatively excluded from
the own-reservation estimate. Results are advisory and timestamped, with page
size/offset, eligibility and reason-code filters. Refresh before planning stock.

Previous Deliveries uses actual completed outbound move lines, scoped by
commercial customer, product and company, with an optional exact delivery
address. Select a particular delivery/lot combination and acknowledge that
shade/calibre are current lot metadata before copying codes or the exact lot.
Incomplete metadata disables copying; no automatic newest-delivery choice or
lot substitution occurs. Confirmed packaging snapshots are distinguished from
current-configuration estimates. Phase 2 never claims verified dispatch
metadata snapshots. Legacy uncontrolled shipment data conflicts with automatic
baseline establishment. Returns show gross, completed returned and net units
separately and never erase the original matching commitment.

Ceramic Dispatch / Operations contains Ceramic Sales Requirements and Customer
Delivery History. Persistent requirements follow allowed-company and source
Sales Order access. Warehouse users with standard inventory access can read
the corresponding sales requirements. Wizard actions recheck supplied IDs and
customer/company relationships. Configuration-only users gain no sales or
inventory access. Audit roles cannot change ceramic requirements; standard
roles remain separately assigned and Odoo permissions remain additive.

Phase 2 verification
--------------------

Run ``.test/run_phase2.py`` using the configured virtual environment. It clones
only the recorded disposable Phase 1 database for upgrade, creates a fresh
disposable database for installation, executes every Phase 1/2 test method,
and runs an independent-connection PostgreSQL revision race. Logs/configuration
and machine-readable evidence remain under .test/. See PHASE2_REPORT.rst there
and REQUIREMENTS_TRACEABILITY.rst for the final verification boundaries.
