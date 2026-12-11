# Ceramic Dispatch Control

Golok Technology · Odoo 20 Community · USD 199 · OPL-1

Verify customer shade/calibre requirements, manufacturer batches, physical boxes
and pallets before completing standard ceramic deliveries. Operators record
observations; an independent inspector checks them. Eligible customer deviations
require private acceptance evidence and independent manager approval. Physical
stock errors cannot be conceded.

## Installation

Place this directory in your custom addons path, restart Odoo, update the Apps
list and install Ceramic Dispatch Control. Standard Community dependencies are
`base`, `mail`, `stock` and `sale_stock`; Odoo installs their dependencies normally.
PDFs require a working Odoo wkhtmltopdf installation with reachable report assets.
No Enterprise Barcode or external service subscription is required.

Back up the database and filestore before upgrades. Test on a disposable copy
first. Uninstallation removes custom configuration, requirements, inspections,
concessions and shipment history according to Odoo semantics. Reinstallation
does not restore that history. Do not uninstall to troubleshoot a live system.

## Quick start

1. Install the addon and assign ceramic roles plus standard Sales/Inventory
   permissions needed by each employee.
2. Configure a company-specific profile for each storable, lot-tracked product
   variant using standard **Units** as its base UoM.
3. Explicitly select one unit = one physical piece or one unit = one complete
   box. Enter tile dimensions, pieces per box, boxes per pallet and optional
   printed coverage. Printed coverage takes precedence over nominal dimensions.
4. Create shade and calibre masters and classify company-owned standard lots.
   Enter manufacturer batch references. Leading zeros in codes remain meaningful.
5. Create a Sales Order and enter customer requirements: shade, calibre, specific
   lot and matching policy. Check matching lot availability for the warehouse.
6. Confirm the Sales Order. Verify confirmed requirement revisions and packaging
   snapshots reached its stock moves.
7. Prepare detailed operations on the standard Delivery Order with actual lots
   and execution quantities. Open **Ceramic Preparation**, assign a different
   authorized inspector and start preparation.
8. Count real stock and record observed product, lot, printed label codes, full
   boxes and loose pieces. Register actual pallet identities and contents.
   Record unpalletized stock explicitly; an estimate is never an actual pallet.
9. Submit preparation. The assigned inspector independently recounts stock,
   checks labels and completes the loading checklist.
10. Correct discrepancies through supported stock operations and a correction
    revision, then repeat inspection.
11. For eligible customer shade/calibre deviations only, complete concession
    inspection, request an exception, give a reason, attach private customer
    acceptance and assign an independent Dispatch Manager for decision.
12. Review readiness and validate the standard delivery. Current stock, evidence
    and approval scope are checked again at completion.
13. Review the completed shipment and print **Ceramic Packing List**.

## Roles and access

| Ceramic role | Responsibility |
| --- | --- |
| Configuration Manager | Product profiles, shade/calibre, lot metadata and company preferences |
| Sales User | Customer requirements, advisory availability and previous matching |
| Warehouse Operator | Stock preparation, observations and pallet registration |
| Dispatch Inspector | Assigned independent recount, checklist and verification |
| Dispatch Manager | Corrections and independent concession decisions |
| Auditor | Authorized read-only history, audit evidence and reporting |

Ceramic roles do not automatically grant standard Sales/Inventory permissions.
Permissions are additive, but independence restrictions still apply. Requesters,
preparation operators and shipment inspectors cannot approve their own shipment.
Configuration Manager alone does not grant operational reporting or approval.
Use active authorized companies; shared products can have separate company
profiles. Shared lots and cross-company operational relationships are unsupported.

## Packaging and history

Only whole pieces and whole boxes are supported. Box mode prohibits loose pieces.
Piece mode allows them only when explicitly configured. Alternate UoMs, fractional
physical quantities, invalid dimensions and non-finite values are rejected.
Display rounding does not excuse a physical discrepancy.

For 600 × 1200 mm tiles and two pieces per box, nominal coverage is 1.44 m² per
box. With printed coverage 1.42 m², 1,000 boxes give 1,420 m². At 40 boxes per
pallet, 105 boxes estimate two full pallets plus 25 boxes (three estimated pallet
equivalents). Actual pallets remain unknown until physically identified.

Used packaging is protected. Create a new variant for different packaging rather
than rewriting used configuration. Completed snapshots preserve confirmed
coverage, quantities, product/lot labels, addresses and pallet contents. Permitted
later display/name changes do not reinterpret historical shipments. The m²/ft²
preference selects stored historical area display.

## Requirements, availability and repeat orders

Policies include same shade/calibre, single lot, specific lot and explicit mixed
lots. Explicit customer codes still apply under mixed policy. Revise confirmed
requirements using the supported revision workflow. Availability shows on-hand,
reserved and free stock, eligibility and exclusion reasons without reserving.
Stock may change after the query.

Review previous shipments and explicitly select the repeat-order matching basis.
An approved historical deviation does not silently change a later requirement.
Legacy stock history without controlled snapshots is labeled as unverified or
current-metadata evidence.

Existing open ceramic deliveries without valid confirmed requirements are blocked.
A Sales User must establish/revise the Sales Order requirement and verify its
propagation to each open move before fresh preparation. Do not remove references
or archive configuration to evade controls. Contact support for inconsistent
legacy routes rather than changing stock states directly.

## Corrections, partial deliveries and returns

Wrong product, missing metadata, label conflicts, shortages, overages, duplicate
pallets, unsupported packages and incomplete inspection are hard blocks. Matching
overall totals cannot conceal offsetting lot differences. Customer acceptance
cannot authorize incorrect physical quantities.

Material changes invalidate verification or approval scope. A Dispatch Manager
records a correction reason and creates a replacement revision. Preserve prior
evidence; repeat preparation, inspection and any necessary approval.

Use native partial delivery/backorder operations. Each shipment needs separate
verification, concession scope and completed snapshot. Matching requirements
continue across partial deliveries. Consumed approvals cannot be reused.

Use standard customer returns linked to original completed moves and lots.
Original snapshots and packing lists remain unchanged. Gross outbound, reliably
linked completed returns and net delivery are separate. Draft/cancelled,
wrong-lot, excessive or unlinked returns are not silently allocated; review
warnings before relying on net values. Outbound return reversals, owner-restricted
stock, alternate units and nested/destination-container packages are outside the
supported ceramic dispatch route and may be blocked.

## Dashboard, reports and privacy

Open Ceramic Dispatch Control → Dashboard. Filter authorized companies,
warehouse, customer, product, material codes and local dates. Readiness buckets
are mutually exclusive; drill-downs open underlying authorized native records.
Shipment counts use headers, quantities use product/lot lines, and actual pallets
use shipment/pallet pairs. Reusing a pallet later records a new movement.

Dates use the user's timezone: scheduled date for open operations, actual stock
completion for shipments. Pending concessions are excluded from decision rates.
Unavailable rates are not invented zeros. Return-period cards and net delivery
for selected outbound shipments have different date semantics. Dashboard readiness
is informational; completion always rechecks under locking.

Official packing lists require controlled completed shipments. They show frozen
product, size, lot/batch, actual codes, boxes, loose/physical pieces, area and real
pallet contents. They exclude private acceptance evidence, internal fingerprints,
employee private details and inventory costs. Direct reports, exports and
attachments retain role, source-record and active-company authorization.

## Troubleshooting

| Issue | Meaning and supported remedy | Responsible role |
| --- | --- | --- |
| Missing profile / invalid packaging | Select correct company/variant, positive dimensions/counts, standard Units and explicit stock mode | Configuration Manager |
| Not lot tracked | Configure storable product and lot tracking before classification; handle existing inventory through standard Odoo operations | Configuration Manager with Inventory authority |
| Missing shade/calibre/batch | Classify the actual company-owned lot from manufacturer labels | Configuration Manager with Inventory access |
| Unsupported UoM / loose pieces | Use standard Units; box mode requires full boxes; new packaging requires a suitable new variant | Configuration Manager / Operator |
| No matching free stock | Review warehouse, reservations, ownership and codes; revise requirements only with customer authorization | Sales User / Operator |
| Missing requirement on open delivery | Confirm/revise requirements and verify move propagation before preparation | Sales User |
| Wrong count / physical label | Recount, correct actual stock and obtain fresh correction inspection | Operator / Manager / Inspector |
| Duplicate pallet/package | Identify the actual pallet and resolve conflicting active claims | Operator / Manager |
| Incomplete or self-inspection | Assign a different authorized inspector and complete recount/checklist | Inspector / Manager |
| Pending concession | Give reason, attach private non-empty acceptance and assign independent manager | Requester / Manager |
| Invalidated approval | Material scope changed; repeat correction/inspection and request replacement approval | Operator / Inspector / Manager |
| Validation blocked | Read server explanation and correct stock, requirement, evidence or permission problem | Relevant operational role |
| Report inaccessible | Check report role, standard source access, active company and completed shipment | Access administrator / Auditor |
| PDF failure | Check wkhtmltopdf, report asset URLs and company layout in a test environment | Odoo administrator |

Never disable security checks or use direct SQL to force completion.

## FAQ

1. **What does it do?** Connects customer ceramic requirements, independent physical
   inspection and supported standard stock completion controls.
2. **Shade/calibre tracking?** Company-specific manufacturer codes link to standard lots.
3. **Can it block incorrect shipments?** Supported outbound paths recheck controls
   at the server completion boundary.
4. **Can managers approve different shades?** Only eligible customer deviations,
   with private acceptance and independent shipment-specific approval.
5. **Approve wrong physical quantities?** No. Correct and reinspect them.
6. **Actual pallets?** Staff register identities and observed contents, with
   supported standard package links.
7. **Automatic matching reservations?** No. Standard Odoo handles reservations.
8. **Partial deliveries?** Native backorders require separate verification.
9. **Previous batches?** Completed snapshots preserve actual material; legacy
   metadata has explicit reliability limitations.
10. **Packing lists?** Native QWeb PDF for authorized controlled shipments.
11. **Multiple companies?** Profiles, stock, reports and evidence use authorized
    company scope; cross-company relationships are rejected.
12. **Enterprise Barcode?** Not required. Ordinary text input is supported; no
    industrial scanner integration is advertised.
13. **Automatic color detection?** No. Staff inspect physical labels and codes.
14. **Manufacturing ERP replacement?** No. This addon focuses on dispatch control.
15. **Demo?** Email Golok Technology using the link below.

## Limitations and support

Human observations must be accurate. Estimated pallets do not prove physical
loading. Availability is time-sensitive. This addon excludes complete ceramic
manufacturing ERP, kiln/sorting integration, AI shade/damage recognition, OCR,
industrial scanners, Enterprise Barcode, reservation/container optimization,
custom valuation/accounting, automatic acceptance, customer approval portals,
customs certification and unrestricted bypass. It cannot protect against a
malicious database administrator, direct SQL or modified server code.

Verified routes and performance are bounded; do not assume universal warehouse
compatibility. Visual browser/responsive checks, genuine promotional screenshots
and publisher-approved assets require separate release evidence. Backend UI
contracts alone do not establish visual correctness.

[Request demo](mailto:patelyash.gokul@gmail.com?subject=Schedule%20Demo%20-%20Ceramic%20Dispatch%20Control&body=Hello%20Golok%20Technology%2C%0A%0AI%20would%20like%20to%20schedule%20a%20demo%20of%20Ceramic%20Dispatch%20Control.%0A%0ACompany%20Name%3A%0AOdoo%20Version%3A%0ABusiness%20Requirements%3A%0A%0AThank%20you.)
· [Support](mailto:patelyash.gokul@gmail.com)

No public demo server or support response-time guarantee is advertised.
