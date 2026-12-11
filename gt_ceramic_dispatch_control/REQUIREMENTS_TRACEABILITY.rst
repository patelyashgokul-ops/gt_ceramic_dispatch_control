Project 091 requirements-to-test traceability
============================================

Phase 5 implementation boundary
-------------------------------

Phase 5 is INCOMPLETE. Source continuity audit found the unchanged final Phase 3
addon, not Phase 4. ``.test/phase5-prerequisites.json`` records the pre-change
hash comparison and missing source models. Physical verification snapshots
cannot be used as completed-shipment snapshots. Existing AC claims below keep
their original scope. ``.test/PHASE5_REPORT.rst`` records actual final execution.

AC-01 through AC-35 review
-------------------------

* AC-01--AC-04: existing configuration/masters/lot behavior; Phase 1 tests.
* AC-05--AC-08: existing packaging/area/pallet calculation behavior; Phase 1
  tests and Phase 3 physical example. Historical completed PDF totals blocked.
* AC-09--AC-15: existing requirements, revision, matching and availability
  behavior; Phase 2 tests. Snapshot-based repeat-order enhancement blocked.
* AC-16--AC-17: existing independent inspection and pallet reconciliation;
  Phase 3 tests. Phase 5 adds submission-based queue reporting.
* AC-18--AC-23: existing physical discrepancy detection and concurrency
  foundations; Phase 3 tests. Persistent Phase 4 exception analytics blocked.
* AC-24: final stock completion guard unavailable in supplied source; blocked.
* AC-25--AC-26: authorized concession request/decision reporting blocked by
  unavailable Phase 4 concession models and protected approval history.
* AC-27--AC-28: Phase 3 independence, evidence and freshness foundations only;
  Phase 4 independent concession approval/invalidation visibility blocked.
* AC-29: authoritative final dispatch authorization unavailable; blocked.
* AC-30--AC-31: existing standard partial/backorder/return regressions retained;
  completed snapshot/packing-list and net historical area enhancements blocked.
* AC-32: existing multi-company/source access tests retained. Phase 5 adds
  operational role checks, filter validation and unauthorized company rejection.
  Missing completed-report/PDF/export security paths are not tested.
* AC-33: partial implementation: native OWL inspection dashboard, authorized
  filters, mutually exclusive current verification states, grouped warehouse
  inspection totals, drill-downs, live page freshness and inspection queue.
  This does NOT complete the requested management readiness/mismatch/shipment/
  concession dashboard. See models/dispatch_reporting.py, views/reporting_views.xml
  and static/src/inspection_dashboard.*.
* AC-34: completed customer packing-list PDF blocked; NOT IMPLEMENTED/NOT TESTED.
* AC-35: Phase 1--3 continuity executed before changes (208 passed). Disposable
  Phase 3 upgrade, fresh installation, Phase 5 subset tests and asset compilation
  results are in .test/phase5-results.json. Phase 4 upgrade and full cross-phase
  integration cannot run without Phase 4. Final completion stays open to Phase 6.

Phase 5 permanent tests and verification evidence
------------------------------------------------

``tests/test_phase5.py`` has meaningful named tests for inspection dashboard
emptiness, role boundaries, combined roles, malicious filters, company isolation,
unavailable filter IDs, revision deduplication, excluded completed/cancelled
pickings, correlated same-line product/shade/calibre matching, scoped drill-downs,
local date boundaries, submission waiting duration, missing deadline behavior,
read-only refresh/stock and snapshot preservation, live stale evaluation,
authorized options, role-specific list/search/graph/pivot metadata, actual backend
JS/template/SCSS bundle generation, pagination and measured fixture performance.

These cover only the implemented inspection subset of P5-T01--T07, T16--T22,
T25--T27, T55--T57, T61, T63--T66, T68--T70. They do not imply full completion of
those requested cases. P5-T08--T15, T23--T24, T28--T54 and T58--T60/T62/T67 remain
blocked for the required completed-snapshot/concession/PDF scope. There is no
claim that all 70 requested cases passed. Every actual method execution is
listed in .test/phase5-results.json; failed intermediate attempts remain retained.

Backend UI contracts and asset generation are distinct from visual rendering.
Browser/CSS/responsive/console checks are NOT TESTED. Computer Use was not used.
PDF rendering/page inspection is NOT TESTED because the completed report is not
implemented. Source API evidence: .test/phase5-source-verification.json.

Final executed Phase 5 subset results
------------------------------------

Final source: Phase 1 (41), Phase 2 (76), Phase 3 (91) and Phase 5 subset (21)
methods all executed: 229 passed, zero failed, zero errors. A separate final fresh
installation executed all 21 Phase 5 methods successfully. Five non-rendering
JavaScript component checks passed. Actual native backend JS/XML/SCSS bundle
generation passed. Existing independent-transaction inspection races passed again
on a separately created disposable clone, preserving the reusable regression DB.

Full evidence and the exact logs are in .test/phase5-results.json,
.test/phase5-final-evidence.json and .test/PHASE5_REPORT.rst. The 35 per-criterion
records (source files, actual method identifiers, execution scope, UI boundary,
limitations and release requirements) are in .test/phase5-acceptance-results.json.
All 70 requested case identifiers are explicitly classified in
.test/phase5-test-case-results.json; blocked and partially tested cases are not
marked fully passed. Prior failed attempts remain in their original logs.

Phase 5 remains INCOMPLETE / NOT READY FOR PHASE 6. Final readiness, concessions,
completed shipment snapshots/reports and customer packing-list PDF are still
blocked by the unavailable Phase 4 source. AC-33 is partial; AC-34 is blocked;
AC-35 remains open. Visual browser/CSS/responsive and actual PDF rendering/page
inspection remain unverified. No Computer Use or release archive was created.

Scope: Phase 1 foundation, Phase 2 requirements/planning and Phase 3 physical
inspection. Earlier-phase sections below retain their historical scope.
Executed outcomes, exact databases, counts and limitations are recorded in
``.test/PHASE2_REPORT.rst`` and the machine-readable evidence it references.
Test names describe business assertions; implementation is not proof of a pass.

Phase 1 continuity
------------------

AC-01--AC-08: product/company configuration, master normalization, standard lot
classification, packaging calculations, UoM and historical protection are covered
by ``tests/test_phase1.py``: P1-T01--P1-T35 plus six extended regressions (41
methods). Those methods also execute in the Phase 2 install/upgrade suites.

Phase 2 primary criteria
-----------------------

* AC-09, customer shade: P2-T01, T03, T06, T09, T22--T23, T38, T45.
* AC-10, customer calibre: P2-T03, T07, T10, T22, T24, T38, T45.
* AC-11, single lot: P2-T15, T26, T43--T48, T51.
* AC-12, explicit mixed policy: P2-T27, T42; business reason and explicit code
  constraints remain mandatory. Historical combinations require selection.
* AC-13, sales-to-delivery propagation: P2-T13--T18, T19, T43--T44, T49, T58,
  ``test_two_step_route_propagation``, ``test_summary_quantities_and_packaging``.
* AC-14, previous delivery matching: P2-T35--T42, T49--T51, T53, T55. Legacy
  current metadata is disclosed and acknowledgement is required in the copying
  action; exact-lot shortages do not substitute another lot.
* AC-15, warehouse visibility: P2-T28--T34,
  ``test_owned_and_external_stock_excluded``. Standard quants are authoritative;
  metadata matching and stock sufficiency are separate results.

Foundations for later acceptance
--------------------------------

* AC-18--AC-21: P2-T05, T22--T27, T48 provide structured product/shade/calibre/
  missing-metadata matching detection. Final dispatch enforcement is deferred.
* AC-28: P2-T13--T16, T19--T21, T54, T56--T57,
  ``test_revision_keeps_reservations_and_reports_mismatch`` and
  ``test_snapshot_survives_product_name_change`` establish immutable revisions,
  reasons, stable packaging, rollback, and stale-edit rejection. Concessions and
  later material-change dispatch controls are outside Phase 2.
* AC-30: P2-T17--T18, T43--T48, T58 and two-step route test cover standard splits,
  backorders and revision identity. Phase 4 completion enforcement remains open.
* AC-31: P2-T49--T51, delivery summary test: original history, related completed
  returns, gross/returned/net units, persistent original baseline.
* AC-32: P2-T06--T08, T30, T37, T52--T55,
  ``test_real_other_company_configuration``, ``test_operator_and_auditor_views``,
  ``test_company_and_move_reference_tampering``,
  ``test_actual_sales_user_confirmation_and_revision`` and ordinary-user test.
  This verifies the Phase 2 boundary, not future operational workflows.
* AC-35: static checks, disposable fresh installation, Phase 1 clone upgrade,
  all project regressions, backend view contracts, transaction failure tests,
  plus independent PostgreSQL-connection revision race in ``.test/concurrency.py``.
  Visual/CSS/responsive rendering is not tested under the user's preference.

P2-T01--P2-T60 method index
-------------------------

Permanent methods in ``tests/test_phase2.py`` are named ``test_p2_tNN_*`` with
one method per requested case, plus 16 extended checks (76 Phase 2 methods total).
The second review adds ``test_audit_unrelated_move_requirement_fields`` (source
access and user-specific computed-value caching),
``test_audit_ordinary_line_conversion_requires_role`` (product/order conversion
role boundary, line/order company consistency and exact fractional validation
using the trusted order company), and
``test_audit_note_revision_preserves_archived_codes`` (unchanged
historical references during a notes-only revision). These three tests first
reproduced defects in p2-audit-20261210_153122.log before the fixes.
T57 tests stale competing revisions and sequence stability. The separate race
uses two real PostgreSQL connections, tests transaction retry, and asserts one
revision ID and revision number. Tests never use a production database.

Phase exclusions
----------------

Phase 4 final stock completion blocking/concessions, Phase 5 reporting and
publication assets are deferred. No release ZIP or publication readiness is
claimed. Advisory services do not create reservations or substitute lots;
standard Odoo reservation behavior remains in force.


Phase 3 criteria and permanent method index
------------------------------------------

All 76 requested cases have named permanent methods ``test_p3_tNN_*`` in
``tests/test_phase3.py``. The method name and assertions are the lookup index;
execution, counts and exact logs are in ``.test/phase3-results.json``. Cases
T72--T74 include deterministic database/lifecycle assertions; actual concurrent
connections are separately exercised by ``.test/concurrency_phase3.py``.

* AC-16: T01--T21, T34--T46, T47--T52. Operator physical observations and assigned
  independent inspector recounts remain separate. No expected-to-actual copy.
* AC-17: T22--T33; ``test_exact_pallet_reconciliation_example``,
  ``test_source_package_scope``, ``test_package_role_and_missing_contents``,
  ``test_mixed_nonceramic_package_scope`` and
  ``test_mixed_product_pallet_preserves_separate_reconciliation``.
* AC-18: T12, T34, ``test_mixed_nonceramic_package_scope``.
* AC-19: T14, T36; wrong printed codes remain visible and block verification.
* AC-20: T15, T37; independent manufacturer-code observations are retained.
* AC-21: T07, T13--T15, T35, T38, T71; central matching reuses Phase 2 metadata
  and historical baseline rules; missing/unknown data cannot silently pass.
* AC-22: T08--T09, T16--T21, T39--T42, T61 and T75. Lot buckets prevent offsetting
  shortages/overages from being hidden by an overall matching quantity or area.
* AC-23: T24--T27, T72--T74 and real preparation/pallet/replacement races.
* AC-27 (foundation): T42--T49, ``test_submitted_operator_and_inspector_evidence_protected``.
  Role/state enforcement is server-side; no self-inspection. Manager concession
  approval remains deferred to Phase 4.
* AC-28: T53--T60, T68; canonical planned/physical/evidence fingerprints,
  protected submitted evidence, immutable snapshots, controlled revision history.
  ``test_context_defaults_cannot_forge_evidence`` and
  ``test_context_attachment_cannot_bypass_finalization`` cover context tampering.
* AC-30 (foundation): T61--T64, ``test_partial_unpicked_move_is_not_shortage`` and
  ``test_completed_lifecycle_allows_pallet_identifier_reuse``. Standard backorders
  retain requirements and do not inherit verification/pallet counts/pass status.
* AC-31 (foundation): Phase 2 return tests remain in the regression suites. T05
  rejects customer-origin operations; no custom return workflow is introduced.
* AC-32: T27, T48--T49, T65--T68, real restricted-user environments and
  ``test_real_two_company_verification_isolation``. Company/source/child/evidence/
  snapshot boundaries are checked with equivalent company data and pallet IDs.
* AC-34 (data foundation): T51--T52 and the pallet example verify physical data
  for a future packing list. The packing-list PDF remains excluded.
* AC-35: syntax/XML/manifest, disposable installation and Phase 2 clone upgrade,
  all Phase 1/2 regressions, 76 requested tests plus extended checks, backend native
  view architecture/actions/domains/required fields/role contracts, rollback,
  standard package operations and real independent PostgreSQL races. Visual
  browser/CSS/responsive rendering remains unobserved and is documented as such.

AC-24 and AC-29 are NOT complete. Phase 4 must reuse the freshness/reconciliation
services at the actual standard stock completion boundary and implement final
transactional enforcement/authorization. No manager concession approval, final
shipment snapshot, dashboard, PDF or publication readiness is claimed.
