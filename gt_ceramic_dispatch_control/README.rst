Ceramic Dispatch Control — Phase 5 in progress
=============================================

Phase 5 status
--------------

The supplied source was the unchanged final Phase 3 addon, version 20.0.3.0.0.
Phase 4 source was unavailable during this implementation. This is a partial
Phase 5 extension, version 20.0.5.0.0, and does not imply Phase 4 completion.
Final stock authorization, persistent mismatch/concession approval and immutable
completed-shipment snapshots remain unavailable. See .test/PHASE5_REPORT.rst.

The Inspection Dashboard reports current open physical verification revisions,
not all open Delivery Orders and not final dispatch readiness. One current
revision per picking prevents historical revisions inflating these counts.
Cards show recorded workflow states; queue rows evaluate freshness live without
performing state transitions. Opening the existing verification form also
computes freshness. No inspection result authorizes stock completion.

Filters validate authorized active company scope, warehouse, customer, product,
shade and calibre. Product/shade/calibre predicates must match the same prepared
line. Date ranges apply to scheduled delivery dates, using the user's timezone
with inclusive local start date and exclusive midnight after the end date.
Shortcuts use that same timezone. Without dates, all open inspection dates are
included. The default scope is the current active company; the backend accepts
an explicit list of active authorized companies, while the dashboard selector
selects one company. Option lists are limited to 200 accessible choices.

The queue shows submission-based waiting hours, responsible users, physical
boxes and registered pallets; these are inspection quantities, not dispatched
quantities. Scheduled date alone determines overdue status. Queue pages contain
20 rows. Warehouse totals group current inspection revisions once per company
and assigned warehouse, explicitly identifying an unresolved warehouse.
Native list/form/search, graph/pivot and authorized standard exports reuse the
existing models and access controls. Configuration-only roles receive no
dashboard access. No new operational ACL or stock completion bypass is added.

Completed-shipment analytics, customer packing lists, return conversions and
concession analytics cannot use these pre-completion verification snapshots as
historical shipment evidence. Those features await the actual Phase 4 source.
No customer PDF, portal publishing or automatic email is provided by this partial
implementation. No release archive is created. Earlier-phase documentation
below describes the original delivered foundation.

Copyright 2026 Golok Technology. OPL-1. Support: patelyash.gokul@gmail.com

This addon implements company-specific packaging, shade/calibre masters, lot
classification, sales requirements, immutable requirement revisions, advisory lot
availability, previous delivery matching and independent physical dispatch
inspection. It does not block delivery completion. No operational demonstration
records are installed.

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
sales confirmation stores its own snapshot on each requirement revision. Phase 3 separately creates protected physical verification snapshots; these do
not represent completed stock shipments. Area calculations never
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

Deferred to later phases: final dispatch blocking and authorization, manager
concessions, dashboards, packing-list PDF, scanner/OCR/manufacturing integration,
portal and release packaging. Phase 3 adds inspection and diagnostic discrepancies
only. No final stock completion gate or manager approval is provided.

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


Physical dispatch inspection (Phase 3)
--------------------------------------

Use an open confirmed outgoing customer Delivery Order with ceramic-controlled
products and confirmed ceramic requirements. In standard Detailed Operations,
record the actual prepared quantities/lots and mark them Picked. Reserved stock
alone is not a physical observation. Click Prepare Ceramic Inspection; repeating
this action opens the same current revision. Read-only view loading creates no
operational documents.

The Warehouse Operator starts preparation, assigns an independent inspector,
and records physical full boxes, loose pieces and manufacturer shade, calibre
and batch codes. Select the matching prepared line explicitly to use its
confirmed packaging snapshot. Unexpected products/lots and unknown printed codes
remain recordable. Unknown products retain raw counts without invented stock
conversions or area. No shade, calibre or stock lot is created from a lookup.
Product barcode, lot/package name and physical pallet identifier lookups use
exact accessible matches through ``dispatch.lookup_identifier(kind, value)``;
ambiguous results require selection. Native text/count fields accept ordinary
keyboard input and keyboard-wedge scanners. No camera, GS1 parser, Enterprise
Barcode or scanner SDK is included.

Create identified physical pallets or leave permitted stock unpalletized. The
actual pallet count is the number of identified records, independent from the
box-based estimate. Identifiers are trimmed and uppercased, preserving leading
zeros, punctuation and internal spaces. Duplicate pallet/package identities are
rejected within a revision and across active company claims. Historical identity
reuse is allowed after cancellation, supersession or completed movement. Creating
an inspection pallet never creates, reserves, moves or repacks standard stock.

For a standard ``stock.package``, select Source or Destination Package explicitly.
The package must occur on picked outbound operations in that role. Contents are
compared to this picking's ceramic execution scope, never all warehouse quants.
Ordinary products in a mixed delivery/package remain outside ceramic inspection.
Nested package/container layouts and consignment scope are explicitly unsupported.
Mixed-product physical pallets retain product/lot reconciliation; their capacity
is reported as not evaluated without a trusted applicable capacity rule.
Single-product pallets use the confirmed boxes-per-pallet capacity. Partial fills
are permitted. Require All Stock Must Be Palletized where that workflow applies.

Attach private evidence through standard chatter attachments before submission.
Submission freezes operator observations, pallets and evidence. The assigned
inspector must be different from the preparing/submitting/recording users. They
enter independent product, lot, counts and printed codes, then Confirm Independent
Recount on every observation. Inspector values remain separate from the operator's
values. Complete the 12 loading checklist items. Failed items need a reason;
Not Applicable needs both a reason and an actually irrelevant supported item.
Recounts and checklist outcomes are protected after they are confirmed.

Record Inspection Outcome evaluates discrepancies. Complete Physical Verification
rechecks everything under lock and creates one immutable scalar JSON snapshot.
A verified inspection does not validate the Delivery Order. Shortages, overages,
wrong lots/codes, offsetting lot differences, inspector differences, missing
metadata, pallet/package differences and incomplete/failed checklists prevent
verification. No manager concession button exists.

Freshness compares canonical SHA-256 material inputs. The form/list exposes a
read-only freshness status; Check Freshness records the stale transition.
Verification always rechecks server-side. Cosmetic product names and chatter do
not invalidate a verification. Material corrections after submission require a
manager to enter a reason and Create Correction Revision. The old record,
observations, discrepancies, attachments and snapshot remain intact; the new
revision starts Draft with a fresh checklist and no copied inspection pass.

A partial delivery compares current picked execution, not the original full order.
Standard backorders retain requirement references but copy no dispatch inspection,
pallets or pass status. Standard cancellation preserves history and releases active
claims. The app uses a company serialization anchor followed by picking/dispatch
locks plus database uniqueness, and relies on normal Odoo transaction retries.
This deliberately serializes concurrent ceramic inspection writes within a company;
large-scale throughput beyond the measured fixture has not been benchmarked.
Application methods never commit manually.

Phase 3 validation uses ``.test/run_phase3.py`` (continuity, upgrade, fresh),
``.test/concurrency_phase3.py`` and ``.test/verify_source_phase3.py``. These tools
create/use only recorded disposable databases. Read ``.test/PHASE3_REPORT.rst``
for exact final run counts, source revision, limitations and acceptance status.
Backend UI-contract verification is distinct from visual browser/CSS/responsive
rendering. Computer Use and screenshots are not used. No release ZIP is created.
