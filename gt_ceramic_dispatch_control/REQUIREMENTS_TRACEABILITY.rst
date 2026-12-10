Project 091 requirements-to-test traceability
============================================

Scope: Phase 1 foundation and Phase 2 sales requirements/planning only.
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

Phase 3 physical verification documents/pallet reconciliation, Phase 4 dispatch
blocking/concessions/concurrent-completion enforcement, Phase 5 reporting and
publication assets are deferred. No release ZIP or publication readiness is
claimed. Advisory services do not create reservations or substitute lots;
standard Odoo reservation behavior remains in force.
