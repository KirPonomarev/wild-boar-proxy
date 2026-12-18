<!-- SPDX-FileCopyrightText: 2026 Kirill Ponomarev -->
<!-- SPDX-License-Identifier: AGPL-3.0-or-later -->

# State Schema

## Schema policy

- every JSON state file must include `schema_version`
- required fields and optional fields must be declared explicitly
- each schema change must define a migration expectation before use
- registry and runtime state use a single-writer mutation model
- concurrent mutators are forbidden
- all writes must be atomic
- partial writes are invalid state, not recoverable success
- schema must support 20 accounts without format redesign

## Registry

`backend-registry.json` is the lifecycle source of truth.

Required top-level fields:

- `schema_version`
- `version`
- `updated_at`
- `stable_default_backend_id`
- `pool_policy`
- `backends`

Required `pool_policy` fields:

- `active_min`
- `active_target`
- `reserve_target`

Current execution-wave meaning:

- `active_min` is the lower policy floor for the managed active pool
- `active_target` is the current staged active-pool ceiling for promotion truth
- `reserve_target` is the minimum reserve floor that promotion must preserve

Current rollout-proof nuance:

- promotion treats `reserve_target` as a floor guard
- stage proof and stage-advance postflight currently apply a stricter exact
  reserve-posture alignment check when asserting canonical stage truth
- surplus reserve can therefore remain promotion-legal while still blocking
  stage proof or stage-advance postflight

Canonical staged policy mapping for the current contour:

- stage `10` sets `active_min = 10`, `active_target = 10`, `reserve_target = 0`
- stage `15` sets `active_min = 15`, `active_target = 15`, `reserve_target = 0`
- stage `20` sets `active_min = 20`, `active_target = 20`, `reserve_target = 0`

Stage selection updates policy truth only.
It does not itself promote or demote any backend, and it does not prove stage
completion by itself.

Required backend fields:

- `id`
- `label`
- `pool`
- `status`
- `manual_hold`
- `auth_ref`
- `fail_count`
- `success_count`
- `last_success`
- `last_error`
- `cooldown_until`
- `notes`

Optional backend fields currently supported by the local contour:

- `added_at`
- `disabled_reason`
- `drain_until`
- `enabled`
- `half_open_since`
- `last_error_class`
- `last_transition_at`
- `priority`
- `proxy_mode`
- `type`

Lifecycle values stored in `pool`:

- `reserve`
- `active`
- `retired`

`manual_hold` is a required registry field.
Transition and routing semantics for hold are defined in [STATE_TRANSITIONS.md](docs/STATE_TRANSITIONS.md).

## Runtime state

`supervisor-state.json` is a snapshot, not the final truth without live checks.

Required fields:

- `schema_version`
- `version`
- `status`
- `effective_mode`
- `last_sync_at`
- `last_error`
- `selected_backend_ids`
- `managed_port`
- `current_proxy_url`
- `stable_default_backend_id`

If `current_proxy_url` is materialized, it is:

- current live control-layer outbound proxy truth
- separate from `last_known_good_proxy_url`
- separate from nested `proxy_reprobe.working_candidate`
- effectful only through a repo-owned activation surface, not by ambient shell
  proxy env alone
- not historical truth by itself
- not final runtime truth without live checks by itself

Optional fields currently supported by the local contour:

- `active_count`
- `reserve_count`
- `retired_count`
- `healthy_count`
- `degraded_count`
- `down_count`
- `selected_backend_ids_observed_at`
- `last_known_good_proxy_url`
- `last_known_good_proxy_observed_at`
- `stable_runtime_consumer_snapshot`
- `selected_backend_snapshot`

The current local contour does not materialize a separate persisted
deep-probe history field.
Proxy-path truth remains carried by bounded owner-path packets and live runtime
attestation instead.

`selected_backend_ids` is a supervisor/runtime snapshot field.
It is not registry lifecycle truth and must not be inferred from active registry
ids or active registry counts.

If `selected_backend_ids_observed_at` is present, it records when the selected
backend snapshot was observed.
Consumers may use it for freshness classification, but cached freshness does
not override live runtime checks.

If `selected_backend_snapshot` is materialized, it is:

- cached bounded local participation evidence
- a read/validation contract for rollout evidence surfaces
- materialized only by the serialized runtime-state owner path in `sync --json`
  after successful sync with managed-listener health verified
- separate from registry lifecycle truth
- separate from active-pool counts
- not final runtime truth without live checks
- not sufficient by itself for `STABLE_20_PROVED`, `SCALE_COMPLETE`, or
  `PILOT_READY`

Required fields if materialized:

- `schema_version`
- `snapshot_kind`
- `source_class`
- `source_name`
- `source_run_id`
- `producer_version`
- `observed_at_utc`
- `selected_backend_ids`
- `selected_backends_digest`
- `claim_scope`

Supported `schema_version`:

- `1`

Supported `snapshot_kind`:

- `selected_backend_participation`

Supported `claim_scope`:

- `bounded_local_participation_evidence_only`

Supported `source_class` values:

- `engine_observed`
- `runtime_observed`
- `supervisor_owner_observed`
- `external_owner_path_observed`

`selected_backends_digest` is the SHA-256 digest of the normalized selected
backend id list.
The normalized list is sorted, string-only, and encoded as compact JSON before
hashing.

Migration rule:

- v1 nested `selected_backend_snapshot` is optional.
- existing flat `selected_backend_ids` plus `selected_backend_ids_observed_at`
  remains legacy-compatible read input.
- no migration may synthesize selected ids from registry active ids, registry
  active counts, routing candidates, or pool policy.
- invalid nested snapshots must be surfaced as invalid and must not be masked by
  legacy flat fallback.

If `last_known_good_proxy_url` and `last_known_good_proxy_observed_at` are
materialized, they are:

- control-layer runtime-state history
- bounded reprobe input only
- separate from `current_proxy_url`
- not final runtime truth without live checks
- not by themselves sufficient to change live `status`, `liveness`,
  `machine_error_code`, `endpoint`, or `current_proxy_url`

If `stable_runtime_consumer_snapshot` is materialized, it is:

- runtime-state snapshot evidence
- not lifecycle registry truth
- not final runtime truth without live checks
- not control-layer target truth

Required fields if materialized:

- `schema_version`
- `activation_method`
- `selected_config_file`
- `selected_source_kind`
- `selected_source_path`
- `activation_outcome`
- `fallback_reason`
- `observed_at_utc`

Current canonical `activation_outcome` values:

- `approved_target_activated`
- `observed_source_selected`
- `observed_source_fallback`

Deterministic stable recovery may refresh this same snapshot topic through the
serialized runtime-state mutation path.
The current recovery owner path in `healthcheck --repair --json` reuses this
snapshot surface and does not require a separate persisted recovery snapshot by
default.
`stable_service_disabled` entry-lane classification remains command-packet truth
by default and does not widen this snapshot schema or introduce a separate
persisted recovery metadata file.

## Mode files

- `runtime-mode.txt` stores desired mode
- `runtime-effective-mode.txt` stores actual mode after preflight

## Control metadata

`approved-repair-target.json` is the control-layer truth surface for the
approved repair-target reference.

It is not:

- lifecycle registry truth
- runtime health truth
- supervisor runtime state
- effective-mode truth

Required fields once materialized:

- `schema_version`
- `target_identity`
- `target_kind`
- `inventory_dir`
- `ownership`
- `location_scope`

`target-switch-transaction.json` is the control-layer transaction metadata
surface for the serialized target-switch apply path.

Required fields once materialized:

- `schema_version`
- `transaction_status`
- `target_identity`
- `target_kind`
- `inventory_dir`
- `reference_file`
- `ownership`
- `location_scope`

The target-switch apply path may also materialize the approved empty inventory
directory:

- `stable-repair-target/`

That directory may remain empty of `codex-*.json` auth files until a later
repair contour opens inventory-population behavior.

`stable repair --dry-run --json` and `stable repair --apply --json` do not
introduce a new persisted repair metadata file in this contour.

Its repair authority and target reconciliation contract remain command-packet
surfaces, while repair apply mutates only the approved control-owned target
inventory entries:

- `stable-repair-target/codex-*.json`

The apply transaction may create ephemeral sibling scratch directories under
`managed/`:

- `.stable-repair-stage-*`
- `.stable-repair-backup-*`

These are process-local transaction mechanics only. They are not persisted
state surfaces and must not remain after success or rollback.

`stable-runtime-config.generated.yaml` is a control-owned generated stable
runtime config artifact.

It is:

- engine-facing derived config
- companion-managed data
- not registry state
- not runtime truth state
- not diagnostics state

It may remain absent until a serialized stable-runtime consumer activation or
deterministic recovery path materializes it inside the current bounded launcher
seam.

The generated config is handed to activation only through the narrow
launcher-scoped `WBP_STABLE_CONFIG` override contract.
That handoff must not become a generic config-routing surface.
Deterministic stable recovery must regenerate this artifact per approved-target
attempt rather than treating a stale artifact as authoritative truth.

## Actor registry

`custom-agent-bindings.json` is the canonical multi-actor registry truth
(schema v2, `AGENT_BINDINGS_SCHEMA_VERSION = 2`).

The local desktop overlay in `custom-desktop/actors.json` stores a revision,
timestamp and up to three ordered external slots. It projects these into
the registry as Agent 2 through Agent 4. Agent 1 is the native participant.
The overlay leaves the primary model unset. The verified profile supplies
the model catalogue, default and reasoning efforts at launch. A role does
not confer any account access or grant permission to run a provider.
The original registry remains available when the overlay is reset.

Starting with 0.9.28 the private desktop record
`custom-desktop/direct-turns.json` contains `version` 1 and a `turns`
map. Each key is the SHA-256 digest of the canonical thread UUID, a colon
and the canonical turn UUID. Its value is the attempt time in Unix seconds.
The map holds at most 10,000 attempts. Entries expire after seven days
and are pruned on the next successful reservation. A lock on the directory
serializes the read and atomic replacement. There are no message contents,
keys, answers or provider names in this file. Keep this local record out
of settings transfers. The scope is a single WBP data root.

The canonical entity separation is non-negotiable:

- actor definition != slot binding != role assignment != permission grant
  != transport session

Required top-level fields:

- `schema_version` (`2`)
- `packet_kind` (`codex_custom_actor_registry_state`)
- `updated_at_utc`
- `registry_revision` (monotonic int, starts at `1`)
- `actors`
- `slot_bindings`
- `role_assignments`
- `agent_bindings` (legacy v1-shaped wire projection)
- `raw_backend_details_exposed` (`false`)
- `secret_value_exposed` (`false`)

Required actor fields:

- `actor_id`
- `display_name`
- `transport_adapter_id` (`native_primary` | `api` | `cli_one_shot` | `cli_acp`)
- `provider_id`
- `model_policy`
- `credential_ref` (broker-owned reference; actors never store secrets)
- `capability_profile_id`
- `permission_ceiling` (`none` | `context_only` | `repo_read` | `repo_write`
  | `browser_read` | `network_read`)
- `enabled`
- `revision` (monotonic int)

Required slot-binding fields:

- `slot_id` (`primary`, `agent_1`, `agent_2`, ...; V1 UI exposes at most two
  external slots)
- `binding_id`
- `binding_revision`
- `actor_id`
- `aliases`
- `enabled`
- `created_at`
- `updated_at`

Required role-assignment fields:

- `assignment_id`
- `assignment_revision`
- `slot_id`
- `role_label`
- `role_instruction`
- `assignment_context_policy` (`continue` | `fresh` | `fork`)
- `scope`
- `expires_at`

Roles are free-form user instructions, never an authority source. Assignment
and role can only request or reduce permission; they never grant it.

Additive legacy carrier fields (documented v1 compatibility, not canonical
identity):

- actor `model_id` — primary-lane model carrier for the runtime-context wire
  projection
- slot binding `route_id` — API-lane route pinning preserved from v1
- slot binding `allowed_actions` — v1 action list preserved in the projection

Credential-shaped fields (`secret`, `token`, `auth`, `credential_value`,
`backend`, `endpoint`, ...) are structurally rejected in every registry
record. Forbidden stale routes (for example `wbp-deepseek-v3`) are rejected
in validation.

Migration rule:

- schema v1 (legacy `agent_bindings` document) migrates to v2 through the
  explicit `actors migrate --apply --json` owner surface using the snapshot/stage/
  verify/switch/rollback transaction model
- `actors migrate --dry-run --json` validates the migration without creating
  the backup directory or changing the registry
- backups are written to `<managed_dir>/actor-registry-backups/` before the
  switch; rollback restores the backup file
- migration never touches credentials or auth material
- the persisted legacy projection must equal the canonical projection
  (round-trip check); mismatch blocks validation

`codex_custom_sessions` (v3) sessions may carry an optional
`actor_registry_reference` (slot/binding/assignment revisions) recorded at
create time so session state binds to canonical registry revisions instead of
hardcoded agent ids.

## Write-surface ownership

- `backend-registry.json` may be mutated only by the serialized account-state
  mutation path
- `supervisor-state.json` may be mutated only by the serialized runtime-state
  mutation path
- `supervisor-state.json.selected_backend_snapshot` may be materialized or
  refreshed only by the serialized runtime-state owner path in `sync --json`
- `runtime-mode.txt` may be mutated only by the mode-selection path
- `runtime-effective-mode.txt` may be mutated only by successful live
  preflight, fallback, or recovery completion
- `approved-repair-target.json` may be mutated only by the serialized
  target-switch selection path
- `target-switch-transaction.json` may be mutated only by the serialized
  target-switch transaction path
- `stable-runtime-config.generated.yaml` may be mutated only by the serialized
  stable-runtime consumer activation path
- `custom-agent-bindings.json` (actor registry, schema v2) may be mutated only
  by the serialized agent-bindings write path or the explicit
  `actors migrate --apply --json` owner surface

Every mutating path must declare which of these surfaces it writes before the
write begins.

## Persistence rules

- atomic write means write to a sibling temp file, verify, and replace in one
  committed switch
- the switch step may not expose partially written JSON or mixed old and new
  state
- UI must distinguish `healthy`, `down`, `stale`, and `unknown`

## Mutation rules

- any operation that changes active routing, registry lifecycle, hold state,
  runtime mode, or managed runtime state must go through one serialized writer
- a mutator may not infer current truth from cache alone when live state is
  required by contract
- runtime snapshot updates may not overwrite registry lifecycle truth

## Migration expectation

Schema migration and legacy import must use one transaction model:

1. snapshot
2. stage
3. verify
4. switch
5. rollback

No migration is considered successful if old and new state are partially mixed.

### Local session and thread recovery in 0.9.28

The legacy session reader validates the single-model manifest and keeps
its original bytes in memory while it prepares and checks schema 3. It
compares the source again before replacing only `session.json`. Both
line-oriented files stay unchanged. Invalid versions and ambiguous JSON
are skipped. The previous manifest survives a failed pre-switch write.
Keep a private copy before manually testing a downgrade of legacy data.
The settings export excludes session history.

The local desktop thread ledger retains at most 240 entries per thread
for up to seven days, with expiry checked on access. The optional
`retained_revisions` array records holes after expiry when clock changes
move entries out of order. An unexplained gap stops recovery. A per-thread
lock covers validation, replacement and summary changes. `title_until`
marks the expiry of a generated title. A manual title uses JSON null.
These limits apply to the WBP thread store. Codex manages its own history.

### Native personal connections

Version 1 connection metadata lives separately from the team in the private
desktop directory. Its profile-scoped record holds a revision, opaque item
identifiers, approved destinations and enabled flags. The only secret is a
generic password in the user's macOS Keychain. Its lookup is scoped to WBP,
the separate profile, item and approved destination. Neither the item nor
its reference belongs in a transferable preset. Missing access, endpoint
drift or cancelled authorization cannot trigger an alternate credential
source. Existing file-based deployments are left intact for rollback.

An optional unique local name distinguishes multiple connections at one
destination. A named row without an item is disabled until a key is added.
Active participants can retain the public name and base in their private
roster after key removal. This is display information only. Sending requires
a matching, enabled binding in the selected profile. Portable settings never
silently convert a named binding to the provider default.

Portable WBP.settings keeps schema 1 for standard endpoints. Schema 2 is
required if any participant uses a named connection. Its public
`connection` field has exactly `name` and `base_sha256` (lowercase SHA-256
of the approved base URL encoded as UTF-8). No URL, profile identity,
Keychain identifier or permission is imported from this field. The
destination Mac resolves it against an explicitly enabled local service.
The digest is only a comparison, never evidence of authority or ownership.
