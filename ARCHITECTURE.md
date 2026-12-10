# Architecture

Two rules shape everything here: **the UI owns no logic**, and **nothing is believed until it is
measured**. `hal_app.py` is a Qt shell over a Qt-free `hal/` package; if a behaviour can be
tested without a window, it does not live in the file that needs one.

## Runtime shape

```
                ┌────────────────────────── hal_app.py (Qt) ──────────────────────────┐
                │ Intent │ Audit │ Plan │ Loop │ (Expert: Prompts, Setup, Audits) │ Chat │
                └───────────────┬─────────────────────────────────────────┬──────────────────┘
                                │ PipelineWorker (QThread)                │ ChatWorker / ProbeWorker
                                ▼                                         ▼
                          hal/engine.py                        hal/chat.py
                     ┌──────────┼───────────┬──────────┐                    │
                     ▼          ▼           ▼          ▼                    ▼
                 gates.py   audit.py    findings.py  ledger.py        acp.py ── backends.py
                     │          │           │          │                 │
                     └──────────┴─────┬─────┴──────────┘                 ├── acp_shim.py
                                      ▼                                   └── (text CLI)
                              providers.py ── proc.py
```

The engine reports through `EngineCallbacks` (log, status, metrics, audit tasks, task status, frame
sample) and knows nothing about widgets. The Qt layer turns those callbacks into signals and paints them.

## The linear flow

The window is one pipeline, and the header carries it: `StepBar` replaces the old status pill (which is
still built, updated and hidden, so every status handler and test keeps working). The rail holds four
steps and is the navigation: each step's dot is green when done, accent while active, red when it failed,
and the tooltip carries the reason.

`hal/pipeline.py` owns everything a window should not: `RunPaths` (one folder per pass, `runs/<stamp>/`
with `INTENT.md`, `findings.json`, `AUDIT_FINDINGS.md`, `AUDIT_PLAN.md`, `AUDIT_QUEUE.json`),
`PipelineState` (`IDLE -> AUDITING -> PLANNING -> LOOPING` with the transition rules in `can()`),
`step_for_artifacts` (where a restart lands), `parse_plan` / `plan_queue` (three core enabled, up to six
optional parked) and `merge_queue` (append by tranche id, never duplicate).

Agents are read-only, so **HAL writes every artifact**: the intent before the audit, the findings after
it, the plan and the queue after the planner turn. That is what lets a restart resume: the stage is
memory, the artifacts are truth, and `step_for_artifacts` decides which step lights up. A grind that ends
with a moved tree schedules a delta re-audit (`delta_between_tranches`), because Tranche 1 moves the line
numbers Tranche 3 would otherwise plan against.

Simple mode (default, persisted as `ui_mode`) hides the workbenches - Prompts, Setup & Gate, Audits,
Throughput on the left rail, Console/Agent Answer/Memory in the dock - and keeps the four flow pages plus
Chat. Expert restores them all. Anything that targets a hidden surface calls `set_ui_mode("expert")`
first, so a fly-over lands somewhere visible instead of nowhere.

## Stacks: toolchains as data

`hal/stacks.py` reads `stacks/<key>/stack.json` from two roots - the bundled assets, then the workspace -
and returns normalized dicts plus a problem list, never exceptions. A manifest may name only a gate that
`hal/gate_registry.py` already registered, and every scanner glob must stay inside the repo (`..` and
absolute paths are refused), because a stack is a *description*: it is not imported and it cannot add a
runner. That is the same trust line the gate registry draws around third-party gate code.

`stack_defaults()` is the only writer-facing part: it turns a stack into `gate_mode`, `prompt_preset` and
the field defaults the Setup tab's **Apply stack** button pushes into the config. Nothing about it touches
the repo. `python -m hal stacks` prints the catalog and exits 1 when a manifest is refused, so a shipped
stack is checked by the same path a user's own file is.

## The three specs

`docs/THE_THREE_SPECS.md` is the contract for the rubric, the builder contract and the invariants file -
what an agent that knows a repository has to write for the audit and the 3-step review to mean anything.
`hal/specs.py` enforces the mechanical half of it: a CLEAN rule, the `---FINDING---` block the parser
actually reads, the `BLOCKED:` escape hatch, and a noise baseline with units. `python -m hal check-specs`
prints one row per file and exits 1 when one is incomplete; the 3-step review refuses to start on the
same condition and names the file, the issue and the page. The prose is never graded.

## Native chrome and UI zoom

A `FramelessWindowHint` window is created without `WS_THICKFRAME`/`WS_MAXIMIZEBOX`, and Windows then
refuses to snap it to a screen edge or run its maximize logic. `enable_native_snap` adds those styles
back in `showEvent`, and `nativeEvent` answers the two messages that follow: `WM_NCCALCSIZE` returns 0
so the client area covers the whole window (the header stays the title bar, no native caption is
drawn), and `WM_GETMINMAXINFO` is clamped to the monitor work area so maximize respects the taskbar.
Verified on a live window: style `0x960f0000`, window rect equals client rect, maximized rect equals
the work area.

`ui_zoom` (0.75-1.75, default 1.0) is one number fanned out three ways: `build_stylesheet(name, scale)`
scales every `Npx` in the QSS template, `_apply_ui_scale` sets the application font, and
`_resize_chrome` re-sizes the widgets that are fixed in code (header, window buttons, eye, composer).
Ctrl +/-/0 are `QShortcut`s on the window; Ctrl+wheel is an application-level event filter, so it works
wherever the pointer is and never scrolls the control underneath. `ui_zoom` is persisted by
`save_config`.

## Gate flow

A queued task goes through, in order:

1. **Pre-flight.** Repo exists, `allowed_folders` resolve, and — if `require_clean_tree` — the working
   tree is clean. A dirty tree is the classic way to benchmark the wrong DLLs. With
   `sandbox_worktree` on, each task then runs in a throwaway `git worktree` beside the app: the
   builder edits that checkout, a green gate commits on `ecs-sandbox/<task>` and merges back into
   the base branch, and a failed or stopped task removes the checkout and its branch. Stale
   worktrees from a crash are pruned at the start of the next grind.
2. **Prompt assembly.** `builder contract → allowed scope → TASK → (volatile) previous defects`.
   Stable material first so the prefix cache survives retries.
3. **Build.** Whatever the active stack's gate declares: a compiler invocation, an engine running a
   headless bench script, or a `cargo build --release` whose bench binary then runs per seed x repeat
   with `BENCH_SEED`/`BENCH_REPEAT`/`BENCH_OUT` set and prints or writes `BENCH_OK_JSON`.
4. **Gate 1 — median tour.** N seeds × M repeats × seconds, warmup excluded, medians of p50/p99. The
   run must satisfy `samples + skipped == phaseTicks` and produce no silent `ERROR:` / `SCRIPT ERROR` /
   parse errors. Provenance: every artifact's mtime must postdate the edit.
Dispatch is a registry lookup: `hal/gate_registry.py` holds one `GateSpec` per toolchain (label,
required tools, config fields, prompt preset, runner) and `hal/gate_modes.py` holds the runners. The
engine, both gate combos and the doctor read the registry, so a new toolchain is data plus a runner.
Prompt specs live in `presets/<name>/` and are copied into `prompts/` on request; the exe bundles
only the generic preset. `stacks/<key>/stack.json` sits one level above: it *names* a registered gate
plus a preset, the audit globs and the field defaults, so a toolchain can be added as data without
touching the registry at all (see **Stacks: toolchains as data** above).

5. **Gate 1.5 — static pre-gate.** Zero tokens: comment stripping plus brace-depth analysis to catch
   `lock(...)` inside hot loops, per-tick allocations, and un-cached lookups. False positives here are
   cheaper than a model round trip.
6. **Gate 2 — blind refuter panel.** Comment-stripped sources + trusted invariants + a compact trusted artifact
   (never the raw 2500-char tail: that truncated JSON once and fed the refuter garbage). The refuter
   returns CLEAN or defects; defects become the next round's feedback and the loop repeats. With
   `refuter_models` set, several blind refuters judge the same payload independently and the verdict
   is any-veto: one defect blocks, and a refuter that never answers is a degraded veto, not a pass.
7. **Commit + ledger.** On pass, auto-commit on the task branch (never push), then append the ledger
   entry with before/after medians, verdict and artifact paths.
8. **Trend book.** The moment Gate 1 returns, pass or fail, the attempt is appended to
   `audits/gate-history.jsonl` in the window's workspace: profile, task, arm, commit, gate mode,
   target phase, verdict, p50/p99, per-seed medians, artifact count and whether a chat turn was
   running. A failed build is booked too, with no medians, so the gap is visible rather than hidden.
   `hal/history.py` renders the same rows into `Documentation/audit/ledger.md`; the Audits tab draws
   them as a p50/p99 line. HAL-side only: neither the builder nor the refuter reads it, and the
   refuter is still judged against the artifact.

With `pause_between_tasks` on, the queue stops after each verified task with status `PAUSED` and
leaves the rest pending, so pressing Grind again resumes exactly where it stopped.

`concurrent_chat` is written into the trust artifact when a chat turn is streaming during the gate, so a
slightly noisy median is later explainable instead of suspicious.

The gate keeps only medians, but each `Artifacts/audit/<arm>/seed*.json` still holds every frame.
`hal/frames.py` reads that `series` back for the human: percentiles recomputed from the samples, frames
above 2x p50 as hitches, worst frames with mode and timestamp, and the artifact's own claimed medians
beside HAL's recomputation so a method difference is visible instead of hidden. `Inspect Frames` in the
Audits tab opens it. Display-only by design: neither the builder nor the refuter reads this, and the
numbers that decide a pass remain the gate's compact artifact.

## Audit pipeline

```
collect folders → strip comments → optional function-scoped diff → chunk (≤200 KB / ≤40 files)
      → per-file cache lookup (sha256 of file + rubric + model) → map: one call per chunk
      → verify each finding against file+line → dedupe (file, line, title) → coverage report
```

- **Comment stripping** keeps line numbers, so every finding maps back to the real file.
- **Chunking** is package-aware: files from the same package stay together, and the planner never
  splits a file. 1733 files / 11.5 MB becomes 75 chunks, under the 120-call ceiling.
- **Cache** is content-addressed, so an unchanged file is free on the next run; promoting a rubric
  changes the hash and correctly invalidates.
- **Verification** is mechanical: a finding whose file or line does not exist is dropped, not reported.
- **Abort rule**: 7 consecutive identical failures stop the run — a broken provider should not drain a
  budget silently.

## Profiles, run artifacts and per-task plans

A **profile** (`hal/profiles.py`) is a preset — repo, folders, gate mode, seeds, rubric, refuter
model — and activating it writes those values into the one live config, so the audit's scope and the
grind's write jail can never disagree. Profiles are local state (`audit_profiles.json`, gitignored).

Each finished audit writes a **run artifact** (`hal/runs.py`): `audits/<profile slug>/<run id>.json`
plus Markdown, holding the profile snapshot, commit/branch/dirty state, rubric digest, model, coverage,
and findings tagged `new` / `carried` / `resolved` against the previous run of the same profile. The
findings table reads those artifacts; the queue is a shortlist the user fills explicitly, and a
mid-grind re-audit merges into that shortlist instead of overwriting it.

A **plan** (`hal/plans.py`) is one task's "how": `plans/<slug>.md` beside the app, attached to a
single task as `plan_path`. The builder prompt becomes
`contract → scope → TASK → PLAN → previous defects`, so a plan reaches only its own task and the global
specs, audit cache and prompt prefix stay untouched. Promoting a plan archives the previous version
under `plans/history/`.

## Gate trust and the builder's tools

`hal/integrity.py` stores digests of the files a pass depends on (gate module, gate wrapper, external
bench script) in the user profile, outside the workspace. Verification happens twice: pre-flight and
again before a pass is accepted, so mid-run tampering is caught. `hal/engine.py` also snapshots HEAD
and branch at pre-flight and refuses a pass when either moved to something HAL did not produce.

The builder's ACP policy (`sandboxed_builder_policy`) allows reads and edits, denies execution and
network, and denies unknown tool kinds by default. It is a permission filter, not a sandbox: an agent
runtime that ignores ACP permissions is out of HAL's reach, which is why the worktree + post-hoc git
jail remains.

## Workspaces and brother windows

One code folder, many windows. `hal/workspace.py` splits the paths the app resolves into
per-window mutable state (`companion_config.json`, `AUDIT_QUEUE.json`, `audit_profiles.json`, plans,
captures, chats, logs, cache, worktrees) and a shared read-only root (`prompts/`, code assets). The
main window's workspace *is* the app folder, so existing behaviour is unchanged; a sibling gets
`workspaces/<profile>-<n>/`.

Splitting off is a process spawn, not a second window in one process: `Send to another window` writes
`handoff/<stamp>-<kind>.json`, seeds the child's `audit_profiles.json` with the active profile, and
runs `hal_app.py --workspace <dir> --profile <id> --handoff <path>`. The child adopts the
profile, parks the handed-over item in its queue or chat composer, and waits. Both processes are
peers: each writes only its own workspace, and a stale `workspaces/<name>` is simply a workspace you
can delete.

## Transitions

`on_tab_changed` is the only place a page animates. `tabBar().tabBarClicked` fires *before* Qt hides the
old page, so that is where the outgoing page is grabbed into a `QPixmap`; a hidden widget cannot be
painted again, and grabbing after the switch returns an empty image. On the switch the ghost becomes a
`QLabel` parented to the `QTabWidget` (not to the page - the page already carries its own opacity
effect and effects do not nest well) and dissolves in 150 ms with `InCubic`, while the new page fades up
in 220 ms on a damped spring (`OutBack`, overshoot 1.4) and its layout margins settle 18 -> 2.4 -> 0.8 ->
0. The float uses keyframes rather than an elastic curve because a layout margin cannot go negative:
an overshooting margin would be clamped and read as a hard stop. Every part of this is skipped at
`whimsy_level: off` and while a run is active, because a benchmark must never animate next to itself.

## Control surface

`hal/mcp.py` is one dispatcher behind two front doors, and it imports no Qt:

- **MCP over stdio** - line-delimited JSON-RPC (`initialize`, `tools/list`, `tools/call`, `ping`) with
  five tools: `hal_status`, `hal_queue`, `hal_findings`, `hal_stacks`, `hal_run`. A bad line is answered
  with `-32700` and the loop continues; an unknown method gets `-32601`; a handler that raises becomes
  `isError: true` with the exception text, never a dead server.
- **Codemode** - `run_code` compiles a snippet with an empty `__builtins__` and a read-only API
  (`status`, `queue`, `findings`, `stacks`, `hal`), returning whatever the snippet leaves in `result`.

`hal_run` is the only tool that starts something: it spawns `python -m hal <command>` detached with its
own log under `logs/`, and refuses unless `confirm` is `true`. The surface is deliberately narrower than
the window - it cannot press Stop, commit, or edit a spec - because those actions belong to the process
that owns the console and the ledger.

## Chat trust boundaries

The chat is the one place a model can talk to you directly, so its privileges are cut twice:

1. **Permission deny-list.** `readonly_policy` inspects each `session/request_permission` and only
   allows read-ish kinds (`read`, `search`, `list`, `fetch`, `think`, `info`, `glob`, `grep`) with no
   mutating or executing verb anywhere in the title or raw input. Everything else is refused and logged.
2. **Content-hash tree assert.** Before and after each turn, `git status --porcelain -z` is hashed per
   path. `git status` alone reports an untracked file identically no matter what was written into it, so
   hashing is what actually catches a smuggled edit. An unattributable change kills the thread; a change
   while a run is active is attributed to that run and recorded as `concurrent_chat`.

Context is explicit: you attach files or folders, the turn's prompt shows a token estimate before send,
and a turn ceiling bounds runaway conversations. There is no implicit whole-repo read.

Promotion is the only write the chat can cause, and it targets `prompts/*.md` — files that live in the
tool directory, not in the audited repo, so it cannot dirty the tree the gates depend on. The previous
version is copied to `prompts/history/` and a diff is shown.

A finished review does not end in the chat: `hal/reviews.py` turns the three critic entries into one
record (`reviews/<stamp>.json`), and `ReviewDrawer` shows it as three stacked cards - critique above,
proposed rewrite below. The rewrite is one read-only turn (`SpecRewriteWorker`) that receives each
file's current text and its critique and answers in `=== SPEC: <name> ===` blocks, so the same strict
parser from the spec wizard applies; `Try again?` scopes that turn to one file, `Rewrite all 3` to
all of them. **Send to prompts** only fills the pane (dirty until Save .md) and plays a fold-and-fly
spark to the Prompts tab. Reviews survive a restart; the drawer reopens the newest one.

The same rule covers the spec wizard (`hal/specs_wizard.py`). **Draft the specs (agent)** runs one
read-only turn with `docs/THE_THREE_SPECS.md` and the facts HAL cannot infer (gate, folders, seeds,
artifact path, noise baseline), and parses a strict `=== SPEC: <name> ===` … `=== END ===` reply into
`prompts/drafts/`. The parser rejects the whole reply on prose outside a block, an unknown or repeated
name, an unclosed block or an empty body, so a half-spec can never be applied; `write_drafts` drops
stale drafts, and `apply_draft` backs the current file up before replacing it. Panes 4-6 are optional,
which is what lets one reply fill all six.

### The pipeline artifacts

A run is a folder. `hal/pipeline.py` creates `runs/<stamp>/` with `INTENT.md`, `findings.json`,
`AUDIT_FINDINGS.md`, then `AUDIT_PLAN.md` and `AUDIT_QUEUE.json`; the newest 20 runs survive. Agents are
read-only, so HAL writes every one of them: the audit reply is parsed (`hal/findings.py`), each finding
gets a stable id derived from severity + location + title, and the Markdown is rendered from the JSON.
That id is what a delta audit diffs against, so re-reading changed files cannot resurrect a fixed item.

`max_rounds` is a real setting now (`round_limit`, clamped 1-10, default 5) instead of a literal in the
engine, and a queue entry with `enabled: false` is skipped: that is where the six optional tranches
park until the Plan page turns them on. `PipelineState` holds the `IDLE → AUDITING → PLANNING →
LOOPING` transitions for the linear UI; the window still drives its own workers until that UI lands.

### Memory and the 3-step review

Nothing about a conversation is reloaded on launch: `ChatThread` lives in memory and each finished turn
is written to `chats/chat-<stamp>.md`. The Memory tab (fourth tab in the right pane) only lists those
files plus the ledger HAL already keeps — `audits/gate-history.jsonl`, `HAL_QUEUE.json`,
`summaries/run-*.md`. "Resume in composer" attaches a transcript as ordinary context, so the next turn
starts a fresh agent session instead of pretending a dead one can be revived.

`hal/memory.py` renders that ledger as the `=== HISTORY (HAL-side) ===` block that `build_prompt`
inserts between the reviewer framing and the rubric. It carries numbers only — gate attempts, queue
counts, run verdicts — never an earlier answer, so a reviewer cannot inherit a claim HAL did not
measure. The "HAL digest" checkbox toggles it and persists as `chat_history_digest`.

The "3-step review" button asks the same question of the three specs in parallel, one ACP session each:
auditor rubric, builder contract, invariants. `merge_critiques` then assembles the three bodies verbatim
with a keyword-derived veto line and no fourth model. That asymmetry is deliberate: a merged answer
feeds `tasks_from_text`, so the text that decides what lands must not itself be a chain of model prose.
One critic failing is isolated; the other two still land.

## Providers and probing

`providers.py` dispatches by role and returns a `ProviderResult` (text, rc, cost, duration, transport
failure). Two transports:

- **text** — a child process with the prompt on stdin, output on stdout. Transport failures retry;
  a child that already answered does not (that would just burn money on a refusal).
- **acp** — JSON-RPC over stdio: `initialize`, `session/new`, `session/prompt`, streamed
  `session/update`, and `session/request_permission` answered by a policy. `AcpSession` keeps one process
  and one session alive across conversational turns; `run_acp` stays stateless for one-shot audits.

`backends.py` probes candidates because the ecosystem moves: an explicit `agent_command_chat`, then
`agy acp`, then `gemini --acp`, then codex through the shim, then vibe through the shim. A candidate
wins only after a real handshake *and* one small prompt, and the winner is remembered in
`chat_backend_name`. Two wire facts are encoded rather than guessed:

- npm-installed CLIs are `.cmd` shims on Windows, and `CreateProcess` cannot launch the bare
  extensionless script — `resolve_bin` handles it.
- `shlex.split` treats `\` as an escape, which mangled `C:\...\python.exe` in `agent_command_*`;
  `split_command` is Windows-aware.
- Image blocks exist in two incompatible shapes: the spec nests the payload under `source`, while
  Antigravity wants `data` + `mimeType` flat on the block (`image: data is required` otherwise). Flat is
  default, the chat retries with the nested shape, and remembers which one worked.

The ACP read loop uses a **stall watchdog**, not a stopwatch: the deadline resets on any traffic, so a
four-minute think is fine and only true silence aborts the turn.

## Capture and vision

Qt grabs the game window (matched on `game_window_title`) and hands bytes to `capture.py`, which owns
everything after the frame exists: the PNG, a JSON sidecar (commit, branch, dirty state, task, exact UTC
instant), retention by count *and* age sorted by capture instant, and promotion into
`Documentation/audit/captures`. Frames live beside the app, never in the measured repo, because a stray
PNG in the tree would block the next grind's clean-tree pre-flight.

True in-engine capture (`get_viewport().get_texture()` → `save_png`) requires editing the game, and tool
code may not write into the audited repo, so it ships as a queueable task
(`capture.in_engine_capture_task()`), not as a hidden write.

## Live telemetry

`Engine.live_span(role)` is the only writer of liveness: `run_agent` wraps every provider call in it,
so the engine knows whether the auditor, the builder or a refuter is running *right now*, and publishes
the count on entry and exit as `metrics["live_agents"]`. The window adds its own workers (a chat turn,
the three chat critics, a probe) in `_live_counts`, merges both with `hal/telemetry.split_live`, and
polls once per 250 ms.

Two surfaces read that poll:

- **Header chip** (`1 live · 1 adv`) — visible on every tab, tooltip lists the roles.
- **Loop & Telemetry** — `Live Agents` (total, split into adversary/author), `Gate Cadence` from
  `audits/gate-history.jsonl` with the age of the newest attempt, `Queue Depth` with refusals, a
  `Spend Rate` derived from `metrics["spend_usd"]` deltas over at least five seconds, and a
  `PhaseSplitBar` fed by `Engine.timings`.

The trend book is re-read only when its mtime moves, because this runs four times a second.

The `AccentBar` under the header is the state's own indicator: still and dim at `IDLE`, a slow sweep
while busy, green static when done, amber when paused/blocked/dirty, and a fast red pulse on error.
Motion is the signal — nothing moves unless something is happening. The ambient overlay consumes the
same liveness: while any agent runs, particle counts scale up to 1.7x and the repaint interval drops
from 66 ms to 52 ms, then both return to calm when the last span closes.

## Ledger, notifications, power

- **Ledger**: one JSONL entry per (task, commit), idempotent on replay, with a generated `ledger.md`.
- **Notify**: `urllib` POST to a configurable base URL (default `https://ntfy.sh`, `NTFY_SERVER` in the
  environment as fallback) with optional `Title`/`Priority`/`Tags` headers, quiet hours, 60 s dedupe,
  two retries, and no paths in the body. The engine fires once at run end with the final status, the round and the latest median;
  `format_message` can carry task, verdict, cost and duration, but nothing fills those yet.
- **Desktop toast**: `hal.notify.DesktopNotifier` settles whether a Windows toast is due (its own
  switch, the selected events, the ntfy quiet hours, the foreground rule and a 10 s dedupe) with no Qt.
  The window's `desktop_toast` draws only the due ones, through its tray icon on the GUI thread. The
  notes come from `run_end_note` (one per run end, `QUEUE DONE` when nothing is left to attempt),
  `audit_note` (from `Engine.audit_result`, which is `None` when no audit ran) and `review_note`.
- **Power**: `sleep|lock|hibernate|shutdown|none`, dry-run support, guards (no live child, no pending
  tasks, clean tree), and a cancellable countdown. `sleep_armed` never survives a restart by design.

## Testing

474 tests, and the separation is asserted rather than assumed:

- `test_engine_qtfree.py` imports the engine with Qt unavailable.
- `test_batched_audit.py` / `test_cache.py` / `test_chunking.py` cover the money paths with a scripted
  provider, so no network is involved.
- `test_history.py` / `test_ui_trend.py` exercise the trend book end to end, including the engine
  appending a point on both gate branches; `test_frames.py` / `test_ui_frames.py` cover the series
  reader against synthetic and truncated artifacts.
- `test_acp.py` / `test_acp_shim.py` / `test_backends.py` run real stdio agents written as throwaway
  Python scripts, including a fake that dies at `session/new` exactly like a retired auth tier.
- `test_ui_theme.py` / `test_ui_chat.py` construct the real window offscreen to verify tab wiring, rain
  suspension, capture gating and promotion.

## Known limits

- Cost over ACP is whatever the agent reports, which is usually nothing; the Spend card shows `--`.
- Capture is an OS window grab, so an occluded or minimised game can yield a stale frame.
- The rain layer is verified offscreen only; visual taste is not unit-testable.
- The median gate is only as honest as the benchmark script it runs.
- A Rust project is verified only if its bench speaks the `BENCH_OK_JSON` contract; the gate runs the
  binary, it does not interpret Criterion output or any other format.
