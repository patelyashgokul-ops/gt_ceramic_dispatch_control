Ceramic Dispatch Control
========================

Odoo 20, version 20.0.5.1.0. Copyright 2026 Golok Technology. OPL-1.
Support: patelyash.gokul@gmail.com.

This addon connects ceramic packaging and customer requirements to independent
physical inspection, final standard stock authorization, controlled customer
shade/calibre concessions, immutable completed shipments and management reporting.
It installs no demonstration stock, approvals or customer operations.

The supplied starting source was the final Phase 3 addon. Following the instruction
to complete development, the missing authorization, concession and snapshot
prerequisites were implemented here. This does not certify an unavailable external
Phase 4 implementation or its database migration. The operational prerequisites
are separately frozen as a reconstructed Phase 4 test baseline, with dashboard,
PDF and return analytics removed. Its actual two-company stock/concession data,
upgrade preservation, full regression and historical PDF checks are recorded in
.test/phase4-to-phase5-upgrade-results.json and .test/phase4-upgrade-populated.json.
Final results and verified scope are in .test/PHASE5_REPORT.rst. Phase 6 is not started.

Configuration and access
------------------------

Assign ceramic roles explicitly. Standard Sales/Inventory access must also be
assigned when the user needs those source records. Configuration Manager alone
does not grant dashboard, shipment or packing-list access. Auditor grants reporting,
without approval or stock completion authority. Permissions are additive. Record
rules enforce source access and active authorized companies, including direct RPC,
export and report execution.

Configure a company-specific ceramic product profile for a storable, lot-tracked
variant using the standard Units UoM. Explicitly choose whether stock units mean
physical pieces or full boxes. Other conversions are rejected. Positive printed
box coverage is authoritative; otherwise nominal dimensions determine area.
Configure normalized manufacturer shade/calibre codes and classify standard lots.
Confirmed customer requirements use revisions; historical protection applies to
used packaging and lot classifications.

Dispatch workflow
-----------------

1. Create a standard Sales Order and record the intended matching requirements.
   Availability and previous-delivery suggestions remain advisory; they do not
   reserve stock or silently substitute lots.
2. Prepare the standard Delivery Order and actual detailed stock operations.
   Open Ceramic Preparation, assign an independent inspector, and start work.
3. Enter physically observed product/lot identifiers, full cartons, loose pieces,
   shade, calibre and manufacturer batch. Register actual physical pallets and
   their observed contents. Estimated capacity is never an actual pallet.
4. Submit preparation. The assigned inspector enters an independent recount and
   completes the loading checklist. Physical discrepancies remain hard blocks.
5. For a customer shade/calibre deviation only, complete physical inspection with
   the dedicated concession inspection action. Request a concession from the
   eligible mismatch, assign an independent Dispatch Manager, give a reason and
   attach private customer acceptance evidence before submitting. The manager
   approves or rejects the exact scope. Operators, inspectors and requesters
   cannot approve their own shipment. Physical shortages and wrong required lots
   cannot be conceded.
6. Validate standard stock completion. The server locks the company baseline and
   shipment, rechecks current physical evidence and approvals, and runs standard
   Odoo stock processing. Only successful completion freezes the shipment and
   consumes applicable approvals. Failure rolls back stock, snapshot and approval
   consumption together. Material changes invalidate verification/approvals.
7. Print Ceramic Packing List from the completed shipment or delivery. An open
   delivery or unauthorized user cannot print an official completed packing list.

Backorders require separate preparation and inspection, completed snapshots and
packing lists. A previous approved deviation is shown as actual historical stock;
repeat orders require an explicit choice of original requirement or actual
previous shipment. Later permitted master/display changes cannot rewrite frozen
product names, manufacturer codes, quantities, packaging, area, delivery address
or pallet contents.

Dashboard and reports
---------------------

Open Ceramic Dispatch Control > Dashboard. Native OWL management reporting offers
validated company (including multiple selected companies), warehouse, customer,
product, shade, calibre and local date filters, plus attention status, severity
and concession state/date selectors. Typeahead searches beyond the bounded initial
lookup choices. Attention pages have 20 rows and recent shipments 10. Native
list/form/search/graph/pivot actions and standard exports retain source permissions.

Open delivery buckets are exclusive: not prepared, preparing, awaiting inspection,
hard blocked, awaiting concession, concession rejected, stale, ready, and ready
with concession. These are informational live checks; final stock completion always
rechecks under locking and never trusts dashboard data or request caches.

Completed counts use immutable successful stock completion snapshots. Quantities
aggregate product/lot lines, shipments count distinct headers, and pallets count
one completed shipment/pallet pair. A reused physical identifier counts again on a
later shipment without altering earlier manifests. Mixed contents stay separate.
Unpalletized quantities create no pallet.

Date semantics: open operations use scheduled delivery; shipments actual stock
completion; mismatches detection; concessions the selected request/decision/
consumption timestamp; returns actual completion. Date ranges use the user's
timezone, inclusive start and exclusive next midnight. Day/week/month trends
include zero periods. Pending requests are excluded from decision duration and
approval-rate denominators. Mismatch occurrences and distinct affected deliveries
are separate; overlapping mismatch quantities are never summed as a loss total.

Returns use standard stock links and lot identity. Gross outbound history and the
original packing list stay unchanged. Allocated returns use historical units/area
ratios. Net selected-outbound metrics subtract all linked completed returns,
independently of return-period cards. Wrong-lot, unlinked and excessive returns
are flagged; unreliable net dashboard values show unavailable. Standard stock
units and physical pieces remain distinct when stock is held in boxes.

Return-period warehouse filters refer to the actual incoming warehouse; shade
and calibre filters use reliably linked frozen shipment material. Unallocated
returns remain visible as uncertainty. Pallet trends count matching physical
pallet records, so a product on one pallet in a two-pallet shipment contributes
one pallet. Warehouse rows provide separate open and completed record links.

Packing lists use native QWeb, the shipment company's standard external layout and
wkhtmltopdf. They show frozen actual products/SKUs, sizes, lot/manufacturer batch,
shade/calibre, boxes, loose/physical pieces, historical area, actual pallets,
mixed contents and unpalletized stock. Current m2/ft2 display preference chooses
between stored historical totals. Internal approval notes/evidence, fingerprints,
staff identities and commercial costs are excluded.

Verification and limitations
-----------------------------

Permanent tests are in tests/. Reusable disposable-database runners, actual logs,
PDFs/page renders, concurrency results and traceability matrices remain in .test/.
No production database is a runner target. Test fixtures are never installed as
production data.

Backend role-specific view architecture, metadata, domains, actions, permissions
and ORM behavior are verified without Computer Use. Authenticated HTTP checks
are distinct from browser rendering. Visual browser/CSS/responsive layout and
browser-console checks remain unobserved under the user's explicit restriction.
Offline PDF page inspection is recorded separately.

Legacy operations without controlled snapshots remain explicitly unverified or
estimated. They are not backfilled as certified shipments. Customer-return
reversals toward a customer cannot bypass control by carrying an origin return
link: the supported preparation scope rejects that outbound route. No additional
return-reversal dispatch workflow is introduced. Advanced conversion, optimization,
certification, automatic approvals/emails, portal and custom financial/XLSX engines
remain outside scope.

No release ZIP, promotional screenshot set or Phase 6 work is generated here.
