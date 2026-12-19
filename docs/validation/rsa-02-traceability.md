# RSA-02 Requirement-to-Code/Test Traceability

OpenSpec: `openspec/changes/rsa-02-research-agent-web/specs/research-agent/spec.md`
All 24 scenarios in the active delta are mapped below. “API/PG” means service/API tests against isolated SQLite and/or real isolated PostgreSQL as named by the fixture; browser references use the real Folio E2E API fixture and deterministic provider/model contracts, not live internet or a live LLM.

| # | OpenSpec scenario | Implementation evidence | Automated evidence |
|---:|---|---|---|
| 1 | Research stays inside the frozen Folio scope | `runtime_service.py`, `source_ledger.py`, `research_tools.py` | `test_changed_nonmatching_page_invalidates_entire_research_search`; `test_search_leads_are_run_local_transient_and_cannot_be_reused_by_another_run` |
| 2 | Internet research is available only when enabled | `tool_registry.py`, `runtime_api.py`, `web_research.py` | `test_web_capabilities_are_research_only_and_explicitly_enabled`; `rsa-02-web-toggle` |
| 3 | Internet research is unavailable | frozen `web_enabled` admission capability | `rsa-02-web-toggle` verifies request flag and no provider call; provider fallback tests verify truthful unavailable state |
| 4 | Keep an unrequested brief in the Session | `runtime_service.py`, `run_service.py` | `test_real_domain_research_changes_behavior_with_evidence`; `research-agent.spec.ts` |
| 5 | Preview a report Page before creation | `research-save.tsx` | `research-visual-acceptance.spec.ts`, `rsa-02-web-evidence.spec.ts` |
| 6 | Save a report without an Editing Run or Proposal | `research_report_service.py`, Research tool registry | `test_report_save_creates_new_page_under_folder_and_replay_is_idempotent` asserts zero Proposal; `test_mode_policy_selects_only_explicitly_enabled_search_tools` |
| 7 | Create a report Page after confirmation | `research_report_service.py`, `knowledge_tree.py` | `research-visual-acceptance.spec.ts`; `test_report_save_creates_new_page_under_folder_and_replay_is_idempotent` |
| 8 | Retry a report Page creation after a lost response | `research_report_models.py`, request binding in report service | `test_report_save_creates_new_page_under_folder_and_replay_is_idempotent`; browser retry in `rsa-02-web-evidence.spec.ts` |
| 9 | Bind an idempotent save request to its parameters | request fingerprint includes owner/workspace/session/turn/title/destination/report/dependencies | `test_report_save_creates_new_page_under_folder_and_replay_is_idempotent` checks changed title conflict |
| 10 | Serialize concurrent duplicate report saves | DB uniqueness + Workspace/Session UoW | `test_concurrent_duplicate_report_save_creates_one_page` (SQLite and PostgreSQL) |
| 11 | Reject a concurrent request-ID parameter change | same unique binding and transaction | `test_concurrent_request_id_with_different_parameters_conflicts` (PostgreSQL); SQLite counterpart checks writer serialization |
| 12 | Do not recreate a Page deleted after a successful save | saved Page identity remains in request ledger; missing/trashed Page returns unavailable | first report-save test permanently empties Trash, replays request, and asserts Page remains absent |
| 13 | Reject an invalid or changed destination | active Folder validation under Workspace write UoW | `test_report_save_serializes_with_destination_folder_move_and_trash` |
| 14 | Preserve user control of the Knowledge write | Research tools are read-only; save route requires explicit user request | `test_web_capabilities_are_research_only_and_explicitly_enabled`; Playwright cancel/create assertions |
| 15 | Preserve source links in the saved report | `_report_blocks()` appends only validated retained source URLs | backend report-save assertion and `research-visual-acceptance.spec.ts` / `rsa-02-web-evidence.spec.ts` |
| 16 | Keep saved Pages independent from Session source removal | saved Page contains ordinary link text, no deletion cascade | first ordering in `test_report_save_and_external_source_delete_serialize_both_orders` |
| 17 | Do not save a report without a successful Turn and confirmation | report service accepts only retained/source-bound successful Research assistant Turn; UI has explicit confirm | `test_report_save_requires_a_successful_source_bound_turn`; Playwright cancel asserts zero POST |
| 18 | Research mode cannot create a Proposal | Research registry exposes no Proposal writer | `test_mode_policy_selects_only_explicitly_enabled_search_tools`; report-save test checks no Proposal rows |
| 19 | Refuse a report whose provenance cannot be reconstructed safely | service resolves full source dependency set and revalidates before writing | `test_report_save_and_external_source_delete_serialize_both_orders`; Citation/source validation in `test_agent_final_output.py` |
| 20 | Serialize source deletion with report save | shared Workspace-then-Session lock order and one UoW | both orderings in `test_report_save_and_external_source_delete_serialize_both_orders` (real PostgreSQL lock wait observed via `pg_stat_activity`) |
| 21 | Serialize destination invalidation with report save | active destination revalidation in the same write transaction | `test_report_save_serializes_with_destination_folder_move_and_trash` covers move, subtree trash, and permanent empty-Trash ordering on PostgreSQL |
| 22 | Citation list does not establish full report provenance | service fingerprints and validates all formal `SessionMessageSourceRow` dependencies plus retained external Citation dependencies | `test_report_save_revalidates_turn_sources_beyond_visible_citation_anchors`; full-page marker retention and exact source identity/quote tests |
| 23 | No destination is selected | root is an explicit valid destination; no request is issued until confirmation | `rsa-02-web-evidence.spec.ts` cancel branch asserts no report-save request |
| 24 | Do not persist a Page without confirmation | preview is read-only; confirmation issues create request | `rsa-02-web-evidence.spec.ts` checks cancel then confirmed API Page creation |

## Migration and persistence evidence

- `0018_external_evidence.py`: external identity, bounded excerpts and Citation relation with owner/Workspace/Session/Turn constraints.
- `0019_research_report_saves.py`: report-save request binding, unique owner/Workspace/Session/request key and created Page linkage.
- `test_evidence_schema_and_same_turn_constraints`, `test_external_citation_persists_only_exact_excerpt_and_deletion_keeps_tombstone`, and `test_transfer_0018_full_session_internal_external_evidence_and_proposals` validate schema, purge/tombstone behavior, migration, repeat-safe copy, and complete records against isolated PostgreSQL.
- `test_0018_snapshot_without_report_save_table_remains_readable` verifies a valid older source snapshot is upgraded/read without pretending it already contains 0019 rows.

## Execution distinction

- The 40 Playwright tests validate actual browser/API behavior using isolated fixtures; they do not substitute for live provider tests.
- Deterministic TestModel tests validate Research strategy branches (sufficient, missing, conflicting, discovered dimensions) and persistence contracts.
- The separate `.local/rsa02-live/real-run-evidence.json` records one real DeepSeek + real free search + real HTML read + Citation + folder Page-save success path. It is an isolated one-off evidence run, not included in deterministic suite averages.
- Remaining pytest skips are reported verbatim in `rsa-02-final-report.md`; no skip is presented as a passing assertion.
