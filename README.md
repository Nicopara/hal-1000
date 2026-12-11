# HAL-1000 (Harness for Adversarial Loops)

```text
                         ▄▄▄▄▄▄▄▄▄▄▄▄▄
                    ▄▄█████████████████████▄▄
                 ▄████████▀▀▀         ▀▀▀████████▄
               ▄██████▀▀      ▄███████▄      ▀▀██████▄
              ██████▀       ▄███████████▄       ▀██████
             █████▀        █████▀   ▀█████        ▀█████
             ████▀        ████▀       ▀████        ▀████
             ████▄        ████▄       ▄████        ▄████
             █████▄        ▀████▄   ▄████▀        ▄█████
              ██████▄       ▀███████████▀       ▄██████
               ▀██████▄▄      ▀███████▀      ▄▄██████▀
                 ▀████████▄▄▄         ▄▄▄████████▀
                    ▀▀█████████████████████▀▀
                         ▀▀▀▀▀▀▀▀▀▀▀▀▀

         ██╗  ██╗ █████╗ ██╗       ██╗ ██████╗  ██████╗  ██████╗
         ██║  ██║██╔══██╗██║      ███║██╔═████╗██╔═████╗██╔═████╗
         ███████║███████║██║█████╗╚██║██║██╔██║██║██╔██║██║██╔██║
         ██╔══██║██╔══██║██║╚════╝ ██║████╔╝██║████╔╝██║████╔╝██║
         ██║  ██║██║  ██║███████╗  ██║╚██████╔╝╚██████╔╝╚██████╔╝
         ╚═╝  ╚═╝╚═╝  ╚═╝╚══════╝  ╚═╝ ╚═════╝  ╚═════╝  ╚═════╝
                       harness for adversarial loops
                ( • )  a red eye that gets brighter while a model thinks
```

![HAL-1000 on Windows: the Intent stage, the workspace rail on the left and the read-only reviewer on the right](docs/screenshot.png)

HAL is a desktop harness for **measured** performance work on a repository. It reads the repo, argues
with it, edits it under supervision, and refuses to call anything fixed until a measured gate says so.
Any toolchain qualifies: a **stack** (`stacks/<key>/stack.json`) names the gate, the prompt preset, the
files the audit reads and the defaults it fills in, and nothing in a stack is executed.

The premise is narrow and deliberate: prose cannot land a commit. Every change goes through a clean-tree
pre-flight, a line-ending guard, a build, a seeded × repeated median gate, a blind refuter that never sees
the builder's reasoning, and an append-only ledger. Anything that would bypass that loop — a chat that
writes files, a model that grades its own homework — is deliberately not here.

**Where it came from.** HAL started as one person's way to debug and optimise a C# game in Godot while the
models kept hallucinating: confident fixes that measured slower, "improvements" nobody could reproduce,
and an agent happily grading its own homework. The answer was not a better prompt, it was a gate — the
Godot C# stack is still the shape it was born in, and it ships as one stack among several, not as an
assumption baked into the app. Reward hacking is the failure mode this whole repo is a rebuttal to: the
builder never sees the refuter's rubric, the refuter never sees the builder's reasoning, the number comes
from a gate the model cannot edit, and the ledger records what actually happened.

## What it does

**Blind audit.** Comment-stripped, package-aware chunks of your source go to a read-only reviewer whose
only input is the rubric, your invariants, and optionally a trusted gate artifact. Findings come back as
strict JSON, are mechanically verified against the file and line they claim, and unverifiable ones are
dropped. A zero-token static pre-gate catches lock contention inside hot loops before any model is
called. Results are cached by content hash, so a re-run over unchanged files costs nothing.

**Grind queue.** Each queued task is attempted by a builder inside a write jail, then verified by the
gates. Failures feed back as a short, specific list of defects. Rounds 1–2 use the fast model, round 3+
escalate to the heavy one. Prompt assembly is stable-prefix-first so the prefix cache survives retries.

**Verification gate.** `dotnet build`, then the median tour across seeds and repeats, with provenance
checks on file mtimes, `samples + skipped == phaseTicks`, and hard failure on silent unity/script errors.
The refuter then judges the code with the gate artifact attached — as data, never as instructions.

**Adversarial chat.** A right-pane tab holding one persistent ACP session with a real agent. It can read the
repo and argue about it; it cannot write. Every mutating or command-running tool is denied by name at the
ACP permission layer, and after each turn the git tree is re-compared by content hash so even an edit to
an untracked file is caught. Anything it wants changed leaves as a queued task.

Conversations are state, so they are kept: each finished turn is written to `chats/chat-<stamp>.md`, the
**Memory** tab lists those transcripts, and **Resume in composer** attaches one as ordinary context for a
fresh session - nothing pretends a dead agent session can be revived. A **HAL digest** block (numbers from
the gate trend, the queue and the run summaries, never an earlier answer) can ride along in the prompt, and
**3-step review** asks the three specs in parallel - one session each - then merges the three bodies
verbatim with a keyword veto and no fourth model.

**Capture.** One button grabs the game window into `captures/` with provenance (commit, branch, dirty
state, task), keeps 100 frames / 30 days, and can promote a frame into `Documentation/audit/captures` as
committed evidence. `Critique frame` sends that frame to a vision-capable backend; nothing else does.

**Whimsy.** Aero floats soap bubbles over the window, Matrix rains glyphs, Hybrid puts them in the
console - one 15 fps overlay that gets denser (up to 1.7x particles) and repaints faster (52 ms instead of
66 ms) while any agent span is open, and is suspended entirely during a benchmark so it cannot perturb the
measurement. Buttons
lift and glow on hover, squash with a ripple on press; the status pill breathes when idle, sweeps
during a run and shakes once on error. Clicks and run-end play synthesised blips (WAVs generated at
startup, no audio assets in the repo). The window itself opens out of a field of sparks and closes by
dissolving back into one: a star-granular dither over a 16 px grid, each cell on its own random
threshold, about 350 ms, skipped while a benchmark runs (`dither_open_close: false` turns it off).
Switching pages cross-fades: the page you left is grabbed before Qt hides it, parked over the new
one as a still image and dissolved in 150 ms while the new page fades up on a damped spring (a 1.4
overshoot that settles rather than bounces) and its content slides the last 18 px into place.
`whimsy_level` (`full` / `calm` / `off`) and `whimsy_mute` in Setup & Gate switch the whole layer down
or off.

**Workspace rail.** The left rail lists every workspace (`hal_config.json` beside the app plus each
`workspaces/*` sibling, with its queued task count) and every audit profile. Clicking a workspace
switches in place: the window keeps its size, zoom and theme where the target workspace's config says
so, reloads repo/gate/seeds/rubric, its queue, its profiles and its last review, and plays a dither
wipe. Profiles reload their preset in place without a rebuild. Switch is refused while a chat, review
or rewrite is running in the current workspace; audits keep running and are paused automatically when
the visible workspace starts a benchmark. The rail collapses to a 44 px spine and the newest three
chat backends stay warm (`_warm_order`).

**Audit artifacts.** A blind audit now writes a run: `runs/<stamp>/INTENT.md`, `findings.json` (stable
ids, severity, `path:line`, verbatim, failure mode, fix) and `AUDIT_FINDINGS.md` rendered from it, kept
for the newest 20 runs. `max_rounds` is a setting (1-10, default 5), and queue entries with
`enabled: false` are skipped so optional tranches can wait their turn.

**Who runs where.** The Chat tab and the review drawer both print one line: `chat · critics · writer:
vibe (shim) | audit · builder: text · <model>`, so the ACP side and the engine's text providers are
never confused. It sits on its own line under the header, where it is never cut off. With
`provider_chat = text` the chip names the CLI instead of saying "backend not probed yet".

**Banner.** The header message is not a log line: info clears itself after 6 s, warnings after 12 s,
errors stay until clicked, hovering pauses the countdown, and a `+N` badge counts messages that
arrived faster than they expired (clicking it opens the Console).

**Review drawer.** A finished 3-step review opens a right-hand sheet with one card per spec file -
the critique with its verdict on top, the proposed rewrite below - and two buttons per card:
**Try again?** rewrites just that file from its critique, **Send to prompts** fills the matching
Prompts pane (pane only: nothing is written until you press Save .md) and flies a spark to the
Prompts tab. **Rewrite all 3** sits in the drawer header, `draft_specs_after_review` turns the
automatic pass off, and every review is kept in `reviews/<stamp>.json` inside the workspace.

**The rest of the loop.** A ledger (`ledger.jsonl` + generated `ledger.md`) that is idempotent per
task+commit, Windows toasts and phone notifications over ntfy, and an optional guarded power action
(sleep/lock/hibernate/shutdown) that refuses to fire while a child process is alive, tasks are
pending, or the tree is dirty.

## Safety model

| Risk | Control |
|---|---|
| Builder edits outside its scope | Write jail over `allowed_folders` + post-hoc `git diff` check |
| Whole-file line-ending rewrites | CRLF/LF guard against `git diff HEAD --numstat` |
| "Fixed" without measurement | 3-seed × 3-repeat median gate; p50/p99 or nothing |
| Builder grading its own work | Blind refuter sees stripped code + invariants, never the diff rationale |
| Chat used as a write bypass | `readonly_policy` deny-list + content-hash tree assert per turn |
| Benchmark run on a contaminated tree | Clean-tree pre-flight; uncommitted work blocks the grind |
| Unknown outcome | Append-only ledger, provenance sidecars, run logs kept beside the app |
| Overnight run that hangs | Stall watchdog (not a stopwatch), turn ceiling, stop button, retries on transport only |

## Driving it

The window is one rail, left to right: **Intent -> Audit -> Plan -> Loop**. The stepper in the header is
both the progress readout and the navigation.

1. **Intent** - say what the audit must look for, and set the round budget per tranche (1-10, default 5).
   Pressing **Start the audit** writes `runs/<stamp>/INTENT.md` first, so the auditor reads a file rather
   than a remembered sentence.
2. **Audit** - one read-only pass over the whole repo. HAL writes the reply back as
   `runs/<stamp>/AUDIT_FINDINGS.md` plus `findings.json`, and the page shows exactly that text.
   **Re-audit changed files** lists what moved since the findings were written.
3. **Plan** - the planner reads the findings and writes `runs/<stamp>/AUDIT_PLAN.md` with **three core
   tranches** (started immediately) and up to **six optional** ones, parked as `enabled: false` in
   `AUDIT_QUEUE.json`. Ticking an optional tranche on this page queues it behind the core three.
4. **Loop** - the mission dashboard: queue, telemetry, sparkline, and **Grind Queue**. Per task: builder
   edits in a worktree, CRLF guard, build, the seeded median run the stack's gate defines, static
   pre-gate, blind refuter panel, then a commit on the task branch and a ledger row. A round that fails comes back as a list of defects, not
   as an argument. When a grind ends and the tree moved, HAL schedules a delta re-audit so the next
   tranche does not plan from stale findings.

**Simple / Expert.** Simple (the default) shows only the four flow pages and the Chat dock. Expert adds
the workbenches: Prompts, Setup & Gate, Audits, Throughput, plus Console, Agent Answer and Memory. The
choice is persisted as `ui_mode`; opening a hidden workbench (a review card's **Send to prompts**, the
banner's console link) switches back to Expert on its own.

**Setup & Gate** still holds repo path, allowed folders, gate mode, seeds, repeats, tour seconds, target
phase, and the checkbox set (clean tree, static pre-gate, function-scoped diff audit, auto-commit, worktree
sandbox). Doctor proves `git` and `vibe` resolve, plus every tool the active stack names (a compiler, a
bench binary, an engine).

**+ Add** and **Send to Queue** from a chat card still work exactly as before: the task lands in the Loop
page with SEVERITY / TITLE / LOCATION / VERBATIM / COST / FIX, and that text is what the builder reads.

The chat is a thinking partner, not a driver: it can read the repo and argue about it, but every tool
that writes or executes is denied, and a turn that touched the tree refuses the next run. Its "how"
leaves as **Send to 3-step review**, **Send to Queue** or **Promote into -> Plan**; a plan is inlined
into that one task's builder prompt. Long-form specs live as `.md` in `prompts/` (builder contract,
invariants, rubric, per-role system prompts) and are loaded at start - edit them there, not in chat.

## The three specs

The audit and the 3-step review read three Markdown files: the **auditor rubric** (what counts as a
defect, and the exact `---FINDING---` block HAL parses), the **builder contract** (the immutable rules
plus the `BLOCKED:` escape hatch) and the **invariants** (the machine facts a blind reviewer cannot
infer from source, starting with the noise floor in ms). They are plain text, swappable in
`Prompts (.md Specs)`, and free to be written by any agent that knows the repository.

[`docs/THE_THREE_SPECS.md`](docs/THE_THREE_SPECS.md) is the contract for what each file must contain -
the four non-negotiable blocks, copy-paste skeletons, the facts HAL cannot invent, and a seven-item
self-check. `python -m hal check-specs` grades the three files mechanically (exit code 1 when one is
incomplete), and the **3-step review** refuses to start while a required block is missing, naming the
file and the issue.

**Draft the specs (agent)** in the same tab hands that page and the repository facts to the chat backend
and asks for one `=== SPEC: <name> ===` block per artifact; the reply lands in `prompts/drafts/` and is
never written by the model itself. **Review drafts...** shows a diff per file, and Apply copies the
current file into `prompts/history/` first - panes 4-6 (the per-role system prompts) are optional, so
one reply can fill all six.

## Install

Windows with Python 3.11+ (developed on 3.14):

```bat
run_companion.bat
```

It creates `.venv` and installs PySide6 on first run, then launches `hal_app.py`. macOS/Linux:
`./run_companion.sh`. Both pass arguments through, so `run_companion.bat --console` keeps a console
attached, and `--workspace`, `--profile` and `--handoff` behave as they do on the executable.

Settings live in `hal_config.json` beside the app (or inside the window's own workspace). To start
from a copy, rename `companion_config.example.json` and set `repo_path`, the toolchain fields your stack
declares and your rubric
paths.

Headless, no Qt at all:

```bash
python -m hal doctor                 # verify every provider hop
python -m hal audit                  # batched blind audit, coverage in the log
python -m hal grind --queue HAL_QUEUE.json
python -m hal ledger --render
python -m hal power --action lock --dry-run
```

### Standalone executable

No Python is needed for the prebuilt build: download `HAL-1000-windows-x64.zip` from the
[latest Release](https://github.com/Nicopara/hal-1000/releases/latest), unpack it anywhere and run
`HAL-1000.exe`. Every commit on `main` is built as well; see **Automated builds** below. To build
it yourself, a normal build is a folder you can move anywhere:

```bat
.venv\Scripts\python.exe -m pip install pyinstaller
.venv\Scripts\python.exe tools\build_exe.py              :: windowed, onedir -> dist\HAL-1000\HAL-1000.exe
.venv\Scripts\python.exe tools\build_exe.py --onefile    :: single file, slower start
.venv\Scripts\python.exe tools\build_exe.py --console    :: console build, for tracebacks
```

The bundle carries `prompts/` and `tools/` inside; first launch copies them beside the executable,
so specs stay editable and the gate scripts stay pinnable. A windowed build has nowhere to print,
so `HAL-1000.exe --console` attaches a console on demand, and an unhandled crash is written to
`logs/crash.log` instead of vanishing. `--workspace`, `--profile` and `--handoff` work the same as
from the launcher.

**Automated builds.** [GitHub Actions](.github/workflows/build.yml) runs the test suite and builds
`HAL-1000.exe` on every push to `main`, and whenever **Run workflow** is pressed on the Actions tab.
Each run carries `HAL-1000-windows-x64.zip` as an artifact for 14 days: download it, unpack it
anywhere and run `HAL-1000.exe`. Push a `v*` tag and the same zip is attached to a GitHub Release
instead, but only once the tests pass.

Each zip carries `LICENSE` and `THIRD_PARTY_NOTICES.md` with a `licenses/` folder: the build
bundles Qt, Python, OpenSSL and a few smaller libraries under their own licences.

### Rust gate

Set **Gate Mode** to *Rust Cargo Build + Bench Median Gate*, then fill **Rust Gate**: the `cargo`
binary, the bench binary name (`target/release/<name>` after the build), the manifest and a per-run
timeout. The gate runs `cargo build --release` once, then the bench once per seed x repeat with
`BENCH_SEED`, `BENCH_REPEAT` and `BENCH_OUT` in the environment.

The bench has one job: print `BENCH_OK_JSON:{"p50Ms": 4.6, "p99Ms": 12.0, "maxMs": 18.0}` (or write
that object to `$BENCH_OUT`). If it writes the file, provenance is checked against it; if it only
prints, the gate checks the bench binary is newer than the last source edit. Per-phase numbers work the
same as in every built-in gate: include `phases` and `phaseTicks` and the
`samples + skipped == phaseTicks` invariant is enforced. Medians, the trend book, baselines and the
refuter panel are all the same code paths - only the builder and the measurement differ.

### Adding a toolchain

A gate is a `GateSpec` in `hal/gate_registry.py` (key, label, required tools, config fields, prompt
preset) plus a runner in `hal/gate_modes.py`. The engine dispatches through the registry, both gate
combos are built from it and the doctor asks it which binaries to look for, so a new toolchain needs
no engine or UI edit. Prompts ship as `presets/<name>/*.md`: the setup tab's **Load preset** copies
them into `prompts/`, and it never overwrites an edit you did not ask for. The executable bundles
only `presets/generic/`, so a download carries no Godot or C# assumptions. Running gates from a
third-party folder is deliberately not wired up: gate code is privileged and pinned, so a plugin
loader needs its own trust story first.

### Stacks: a toolchain as data

A **stack** is `stacks/<key>/stack.json`: which registered gate to dispatch to, which prompt preset it
ships, which globs the audit should read, and the config defaults it fills in. It is a description, not
a plugin - nothing in it is imported or executed, and the gate it names has to exist in the registry, so
a stack cannot smuggle in code. `stacks/` ships four: `godot_csharp`, `cargo_bench`, `generic` and
`python_pytest` (pytest plus a pyperf median through an external bench script).

```json
{
  "key": "cargo_bench",
  "label": "Rust (cargo build --release, bench binary)",
  "gate": "cargo_bench",
  "preset": "generic",
  "scanner": {"include": ["**/*.rs", "Cargo.toml"], "exclude": ["**/target/**"]},
  "fields": [{"key": "cargo_manifest", "label": "Manifest", "default": "Cargo.toml"}]
}
```

**Setup & Gate -> Toolchain stack -> Apply stack** writes the gate, the preset and those defaults into
the config (it changes nothing in the repo), and the line beside the picker shows what the audit will
read and skip. Add your own by dropping a folder in the workspace's `stacks/`: same key overrides a
shipped one, and `python -m hal stacks` lists every stack, refusing the broken ones with a reason
(unknown gate, a glob that climbs out of the repo, an unknown key). The executable bundles `stacks/`,
so a download can still start on any toolchain.

## Control surface: CLI, MCP and codemode

The window is not the only way in, and the same seams are exposed three ways so the app can be driven
from a script, a terminal or another agent - or, honestly, in case a future HAL-2000 wants to be built
by this one.

```bash
python -m hal audit | grind | doctor | ledger | check-specs | power | stacks | mcp | code
```

- **CLI** - `audit`, `grind`, `doctor`, `ledger`, `check-specs`, `power`, `stacks`, `mcp`, `code`. It
  loads the same `hal_config.json` the window writes, so a headless run measures with the same gate.
- **MCP 2.0 over stdio** - `python -m hal mcp` speaks line-delimited JSON-RPC: `initialize`,
  `tools/list`, `tools/call`, `ping`. Five tools: `hal_status`, `hal_queue`, `hal_findings`,
  `hal_stacks` and `hal_run`. Point an editor or an agent host at that command and HAL becomes a tool
  rather than an app. `hal_run` starts one of the CLI commands detached, with its own log under
  `logs/`, and it refuses without `confirm: true` because an audit spends tokens and a grind edits
  files.
- **Codemode** - `python -m hal code "result = queue()['count']"` (or `--file`) runs a snippet against a
  read-only API: `status()`, `queue()`, `findings()`, `stacks()`, `hal(name, **kwargs)`, and whatever you
  leave in `result`. No imports, no builtins, no writes: the snippet reads the same JSON the panel reads.

Both live in `hal/mcp.py` and import no Qt, so a test drives them without a window
(`tests/test_mcp.py`). Codemode executes code you hand it with the app's own permissions: it is a local
developer tool, not a place to paste a stranger's snippet.

## Backends

`provider_auditor` / `provider_builder` / `provider_chat` each accept `text` or `acp`. Override the
command with `agent_command_<role>`; any text CLI can be wrapped as an ACP agent with
`python -m hal.acp_shim -- <command>`. The shim advertises prompt support only — no filesystem,
no terminal — so scope safety stays with the engine's own checks.

The chat does not trust a vendor to stay working: it **probes** candidates (explicit command, then
`agy acp`, then `gemini --acp`, then codex, then vibe through the shim) and keeps the first that
completes a handshake *and answers one small prompt*. Vendors retire auth tiers and exhaust quotas; a
dead credential should fail a probe, not your afternoon.

## Layout

```
hal_app.py        Qt shell: widgets, workers, signals (no business logic)
hal/engine.py     queue, gates, jail, ledger, run end
hal/audit.py      comment stripping, diff scoping, static pre-gate
hal/findings.py   strict JSON contract, one repair pass, evidence verification
hal/chunking.py   package-aware chunk planning, dedupe, coverage
hal/cache.py      content-addressed per-file cache
hal/gates.py      normalise-to-HEAD, seed parsing, gate re-exports
hal/gate_registry.py  one GateSpec per toolchain: label, tools, fields, preset, runner
hal/gate_modes.py the gate runners themselves (Godot C#, cargo, generic script)
hal/presets.py    copy presets/<name>/*.md into prompts/, never over an edit
hal/history.py    gate trend book: every attempt, p50/p99, per-seed medians
hal/frames.py     per-frame series reader, hitch stats, artifact discovery
hal/integrity.py  gate pins: digest, drift, blocking
hal/providers.py  text/ACP dispatch, provider results
hal/acp.py        ACP client, persistent sessions, image blocks, policies
hal/acp_shim.py   text CLI → ACP adapter
hal/backends.py   candidate discovery and probing
hal/chat.py       conversation state, attachments, promotion, tree assert
hal/profiles.py   named audit presets (repo, scope, gate, seeds, rubric, model)
hal/runs.py       audit run artifacts, new/carried/resolved, resume cost
hal/plans.py      per-task implementation plans, inlined into the builder prompt
hal/sandbox.py    per-task git worktree sandbox, merge-on-green, stale prune
hal/workspace.py  per-window state: config, queue, plans, captures, logs
hal/handoff.py    the item a brother window receives when it splits off
hal/capture.py    frame store, provenance, retention, promotion
hal/theme.py      palette tokens → QSS, rain layer decisions
hal/sounds.py     synthesised blips, generated at startup (no audio assets)
hal/notify.py     ntfy POST with quiet hours and dedupe; Windows toast decisions
hal/power.py      guarded power actions
hal/ledger.py     JSONL ledger + markdown render
hal/runlog.py     per-run logs and summaries with retention
hal/doctor.py     environment and provider checks
hal/stacks.py     declarative toolchain stacks: validate, list, apply defaults
hal/cli.py        headless entry point
presets/                shipped .md specs per toolchain (exe bundles only presets/generic)
stacks/                 stack.json per toolchain: gate, preset, audit globs, defaults
tools/                  standalone gate and CRLF scripts
.github/workflows/      tests, executable build and release on GitHub Actions
docs/                   architecture, worked example, screenshot
licenses/               full texts of the third-party licences the Windows build needs
LICENSE                 MIT
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for the data flow and the trust boundaries, and
`presets/godot_csharp/` for the specs a Godot C# project starts from (the executable ships only
`presets/generic/`).

## Audits, profiles and per-task plans

An **audit profile** is a preset: repo, allowed folders, gate mode, seeds, rubric and refuter model.
Activating one applies it to the live config, so the grind's write jail and gate come from the same
values the audit used. Every finished audit writes `audits/<profile>/<run id>.json` plus a readable
`.md` beside the app — coverage, commit, rubric digest, model, and findings tagged **new**, **carried**
or **resolved** against the previous run of that profile. Findings live in those artifacts; the queue
only receives the ones you enqueue.

The chat can hand work over without touching the global rubric: **Send to Queue** parses the
reviewer's last answer into a task, and **Promote into → Plan** writes `plans/<slug>.md` for the
selected task. That plan is inlined into *that task's* builder prompt (`TASK:` then `PLAN`), so one
job's "how" never pollutes every other round.

## Brother windows

**Send to another window** spawns an independent process on the same code with its own workspace
(`workspaces/<profile>-N/`): its own config, queue, plans, captures, logs and sandboxes, sharing only
the read-only `prompts/` folder. The header button splits with the active profile; the queue and
finding context menus split with that item, writing a handoff JSON the child parks in its queue or
chat composer. Nothing runs there until you press a button. Closing either window leaves the other
alone. Siblings reveal themselves with a short grow-and-fade, and the parent paints a ring burst while
the child boots.

Per-role system prompts are optional: `prompts/system_auditor.md`, `system_builder.md` and
`system_chat.md` are edited in Prompts (.md Specs). Blank keeps the built-in framing exactly; filled
prepends `=== SYSTEM (<role>) ===` above the payload, and the auditor's text also folds into the
generated `.vibe` agent TOML.

## Look and feel

Four themes share one painter: **aero** (soap bubbles), **matrix** and **hybrid** (glyph rain) and
**ad astra** (a PS3-era star field in cold white and gold) - which is now the default for a fresh
config; a saved theme is respected. The overlay is activity-reactive — it
drifts when idle and brightens while agents work — but it switches off entirely during the benchmark
window, because repainting while frame times are measured would corrupt the numbers the gate judges.
Tabs fade in and float up with a spring overshoot; whimsy `off` disables both.

The window is frameless: the header **is** the title bar. Drag it to move, double-click to maximize,
and drag it to a screen edge to snap - HAL puts `WS_THICKFRAME`, `WS_MAXIMIZEBOX` and `WS_SYSMENU` back
on the native window in `showEvent` and answers `WM_NCCALCSIZE` itself, so Windows runs its own
drag-snap, half-screen and resize logic while the header stays ours; `WM_GETMINMAXINFO` is clamped to
the monitor work area so a snapped window never hides under the taskbar. The Windows 11 Snap Layouts
flyout on hover still does not appear, by choice. Three activity dots sit next to the title - breathing
while an agent works, still when idle, one red on a refusal - and min / max / close live on the right,
with close hiding to tray. Fold and the secondary actions stay: Fold as a button, **Send to another
window** and **Hide Console** behind the overflow. Windows 11 rounds the corners through DWM.

The whole UI zooms: **Ctrl +**, **Ctrl -**, **Ctrl 0** (reset) and **Ctrl+wheel** anywhere in the window
scale between 75% and 175%. The stylesheet's pixels, the application font and the fixed-size chrome
(header height, window buttons, eye, composer) scale together, and `ui_zoom` persists in the config.

A 2 px bar under the header is the state made visible: still and dim at `IDLE`, a slow sweep while an
agent works, green when done, amber for paused/blocked/dirty, and a fast red pulse on error. Motion means
work; nothing moves otherwise. Beside the dots, a chip reports live agents (`1 live - 1 adv`) with the
role list in its tooltip.

The chat transcript is a list of message cards. Every reviewer card can re-ask its own question across
the three specs (**Send to 3-step review**), turn itself into queue tasks (**Queue**), or be written into the
rubric, contract, invariants or a plan (**Promote into...**).

## Refusals, panels and throughput

Two agents by design: one writer with an allow-all tool policy inside the write jail, and one blind
refuter with a deny-all policy that only ever sees comment-stripped sources. The split exists so prose
can never approve its own edit. Scaling happens on the review side: `refuter_models` names a comma
list of models, each becomes one blind refuter, verdicts are OR-ed (any veto blocks), a refuter that
cannot answer is retried once and then counts as a veto with the run marked degraded. Builder
escalation is unchanged: rounds 1-2 use `builder_model`, rounds 3+ use `escalation_model` when set.

Every refusal path says it out loud - jail break, builder `BLOCKED:`, static pre-gate, and a chat turn
that touched the tree:

    [REFUSE] HAL  I'm afraid I can't do that. the builder edited outside the allowed scope. | files: ...

That reaches the console, the banner, the eye (yellow flash) and the sound bank. Audit chunks run
with up to `audit_parallel_chunks` concurrent calls (default 3), and the Throughput tab shows
accumulated wall-clock per phase (builder, gate, refuter, audit), model calls and refusals; the same
timings are written into every audit run artifact.

Every gate attempt - pass or fail, medians or not - is also booked in `audits/gate-history.jsonl`
inside the window's workspace, and the Audits tab draws that book as a **Gate trend** chart (p50
green, p99 amber, red ticks for failed attempts). The same table is regenerated into the repo's
`Documentation/audit/ledger.md`, so a slow creep across ten rounds is visible as a slope instead of a
single sparkline point. It is HAL-side data: the builder never sees it, and the refuter is still
judged only against the artifact.

The **Inspect Frames** button next to the audit runs opens the per-frame series the driver
already writes into `Artifacts/audit/<arm>/seed*.json`: every frame, the 16.7 ms budget line, the
hitch threshold (2x p50), the worst frames with mode and timestamp, and the artifact's own claimed
p50/p99 beside HAL's recomputation from the series. They differ slightly because the driver has its
own percentile method - showing both is the point. Display-only: no agent reads it.

## Live telemetry

`Engine.live_span(role)` wraps every provider call, so liveness is measured rather than guessed: HAL knows
whether the auditor, the builder or a refuter is running right now, and the window merges that with its own
workers (a chat turn, the three critics, a probe) on a 250 ms poll.

- **Header chip** - live agents and how many of them are adversaries, role list in the tooltip.
- **Loop & Telemetry** - `Live Agents` (adversary/author split), `Gate Cadence` (attempts per hour plus
  the age of the newest attempt from `audits/gate-history.jsonl`), `Queue Depth` with refusals, `Spend Rate`
  from `spend_usd` deltas, and a `PhaseSplitBar` over the accumulated engine timings.

The trend book is re-read only when its mtime moves. `hal/telemetry.py` holds the maths and is Qt-free, so
the numbers are unit-tested without a window.

## Notifications

### Windows toasts

On the same desktop, HAL also raises a Windows notification. It needs no topic and no network: the
window's tray icon shows it. One toast goes up when a run ends (CONVERGED / BLOCKED / STOPPED /
ERROR), one when the queue is emptied, one when a blind audit finishes and one when a 3-step review
finishes, failure included. An emptied queue is a single toast, `QUEUE DONE` carrying the outcome,
never two. The text is the same minimal message ntfy gets - task counts and the latest median,
never a file path.

The switch is **Windows toasts** in Setup & Gate, on by default, with a **Test** button that shows
one immediately. Three rules keep it quiet: the ntfy **Quiet** window applies to toasts as well,
nothing pops up while a HAL window is the active window, and the same text is not repeated within
10 s. Windows names the sender after the program running HAL, so a toast raised from source says
`Python`; it does not carry HAL's own name or icon.

### ntfy (phone or web)

HAL POSTs to `https://ntfy.sh/<topic>` by default, and the server is configurable in Setup & Gate (or
`NTFY_SERVER` in the environment), so a self-hosted ntfy with auth also works. The topic is whatever you
type there (`NTFY_TOPIC` is the fallback), and **Test** sends one message immediately. Besides the body -
final status, the round, the latest median, never a file path - HAL can send `Title`, `Priority` and
`Tags` headers; leave priority at `-` to send none. The engine
fires once at run end (CONVERGED / STOPPED / FAILED and friends); `format_message` can also carry task,
verdict, cost and duration if a caller fills them, and quiet hours (`23:00-08:00` by default), a 60 s
dedupe and two retries are already in place.

Reading it away from this PC is ntfy's job, not HAL's:

- **Phone**: install the ntfy app and subscribe to the same topic. Android goes through ntfy.sh, iOS
  through the app's own relay.
- **Browser**: open `https://ntfy.sh/<topic>` and press Subscribe. That page keeps receiving while the
  tab is open; the ntfy web app can also register for Web Push so alerts arrive with the tab closed.
- **Any other machine or CI**: `curl -d "HAL: build done" https://ntfy.sh/<topic>`, or in PowerShell
  `Invoke-RestMethod -Method Post -Body "HAL: build done" -Uri https://ntfy.sh/<topic>`. Add
  `-H "Title: HAL" -H "Priority: high" -H "Tags: white_check_mark"` for a title, urgency and icon - HAL
  itself sends no such headers yet.

The topic is the password: anyone who knows it can read your messages and post their own. Keep it long
and random, and if you want real privacy self-host ntfy with auth and point the server field at it.

## Trust boundaries, honestly

The auditor runs `deny_all`. The builder runs read+write inside the write jail with **shell and
network denied** (`builder_deny_shell`, on by default), so it cannot run `git`, `gh`, `dotnet` or reach
a remote; a vendor that cannot edit without a shell will say so in the doctor instead of silently
getting permission.

Gate tooling is pinned, trust-on-first-use: `Pin gate scripts` records the digest of
`tools/godot_csharp_gate.py`, `hal/gates.py` and any external bench script in
`%APPDATA%/HAL/gate_pins.json`. A run refuses (`REFUSED`, with the HAL line) if those files differ at
pre-flight, and re-checks at artifact time - because a file can change mid-run. HEAD and branch are
captured at pre-flight and asserted again before a pass is accepted; a commit HAL did not make voids
it and the reflog tail is printed as evidence.

What this does **not** do: stop an agent that can write to those paths. Same user, same permissions.
Real isolation needs an OS boundary (separate local user, low-integrity token, Windows Sandbox, WSL2
container) and is not implemented. And these policies only bind if the vendor routes tool calls
through ACP permissions - a runtime that bypasses them makes the deny advisory.

## What this is not

- **Not a general coding agent.** The chat is read-only by construction; the builder only edits inside
  the jail and only on a branch, and nothing pushes to a remote.
- **Not a general build system.** Four gates ship (a Godot C# build plus rendered tour, a headless
  script bench, `cargo build --release` plus a bench binary, and a bare external script), and a fifth is
  a `GateSpec` plus a runner behind the `BENCH_OK_JSON` contract. HAL also edits the repo you configure,
  not itself: building HAL-2000 means a queue of tasks against HAL-2000's repo, each judged by that
  repo's gate - which is exactly why the cargo and stack seams exist.
- **Not a benchmark harness you can trust blind.** The median gate measures what your script reports;
  if the script is wrong, the gate is confidently wrong. That is why the artifact carries provenance.
- **Not vendor-independent.** `agy`, `codex`, `gemini` and `vibe` all changed under this tool during
  development. The probe exists because of that, not despite it.
- **Not finished.** GPU timing, in-engine capture, and cost accounting over ACP are open (see the
  architecture doc). Autonomy is bounded by design: auto-commit on the task branch, never push.

## Tests

```bash
.venv/Scripts/python.exe -m pytest        # 721 tests, Qt-free core + offscreen UI checks
```

The core (`hal/`) has no Qt import at all, which is what makes the CLI and the tests possible;
`tests/test_engine_qtfree.py` asserts that separation rather than assuming it.

## License

MIT, see [LICENSE](LICENSE). The Windows build bundles third-party components that keep their own
licences; they are listed in [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
<img width="1475" height="2592" alt="imagen" src="https://github.com/user-attachments/assets/4ec12434-8e5c-4ad4-a010-0390cac02c68" />

