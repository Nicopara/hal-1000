# The three specs: what an outside agent has to write

HAL runs a three-step review against three Markdown files. An agent that knows a repository — but not
HAL — can write all three, provided it follows the contract on this page. Nothing here is HAL-specific
knowledge: it is the shape the files have to take for the machinery to stay honest.

| File | Config key | Goes into | Seen by |
|---|---|---|---|
| Auditor rubric | `auditor_md_path` | the blind audit prompt, and the chat's trusted rubric | auditor / refuter panel, chat, 3-step review |
| Builder contract | `builder_md_path` | the builder prompt as an immutable prefix | builder only |
| Invariants | `invariants_md_path` | the audit prompt, after the contract | auditor / refuter panel, 3-step review |

Three properties matter more than the wording:

1. **The auditor must be falsifiable.** Every claim it makes has to point at code that HAL can verify
   mechanically, or it is dropped.
2. **The contract must be followable and escapable.** Rules the builder can satisfy, plus one honest
   way out (`BLOCKED:`) so a bad target produces a refusal instead of a fake result.
3. **The invariants must contain what code cannot reveal.** Machine noise, intentional quirks, and
   measurements that live outside the repository.

If a file fails its section below, the review still runs — it just stops meaning anything.

## The auditor rubric

HAL parses three output shapes and nothing else:

- the literal word `CLEAN`, meaning zero verified defects;
- a JSON list, or `{"findings": [...]}`;
- blocks introduced by `---FINDING---`.

The block format is the one that survives transport noise, so write the rubric around it.

### Non-negotiable blocks

**1. The CLEAN gate.** One sentence that says what CLEAN means and how narrow it is, for example:

> If the tranche survives every check below with zero verified defects, output ONLY: CLEAN

**2. Verbatim evidence.** No quote, no report. HAL verifies the claimed `path:line` against the real
file and drops the finding when the line does not contain what the reviewer quoted.

**3. The output format, byte for byte.** Field names are parsed, so keep them:

```
OUTPUT FORMAT (repeat per finding):
---FINDING---
SEVERITY: CRITICAL | HIGH | MEDIUM
TITLE: Short Title
LOCATION: path/to/file:L12-L18
VERBATIM: exact lines copied from file
COST: exact race, crash, allocation, invalidation bug, or measurement flaw
FIX: 1-2 sentences describing the smallest surgical fix
```

**4. A refusal to praise.** The auditor is a refuter: "looks good" is not an output, and CLEAN is the
only positive result allowed.

### What to put in the checklist

Write the categories as *tests a defect must fail*, not as advice, and keep each one checkable from
the files the auditor is given. Categories from a real Godot/C# use:

- SceneTree and .NET concurrency (unsynchronised writes, locks inside per-entity loops)
- Hot-path allocations and cache invalidation
- Measurement traps (threshold-gated logging, broken sample arithmetic, single-run claims)
- Chunk borders, seams and LOD jitter (structural invariants plus the metric that proves them)

Any claim the auditor cannot settle from code or the attached artifact does not belong in the rubric —
it belongs in the invariants file as something the reviewer must be *told*.

### Skeleton

```markdown
You are an adversarial <language/engine> refuter. Attempt to falsify every performance or
correctness claim. NEVER praise.
If the tranche survives every check below with zero verified defects, output ONLY: CLEAN

RULES:
1. READ-ONLY: do not rewrite files or output full scripts.
2. VERBATIM EVIDENCE: every finding quotes exact file:line and the exact offending lines.
3. CONCRETE FAILURE MODE: name the race, crash, allocation, invalidation or measurement flaw.
4. NO FLUFF: no style opinions, no speculative warnings.

CHECKLIST (flag only verified violations):
1. <category>: <what counts as a violation, and where it hurts>
2. <category>: ...
3. <category>: ...

OUTPUT FORMAT (repeat per finding):
---FINDING---
SEVERITY: CRITICAL | HIGH | MEDIUM
TITLE: Short Title
LOCATION: path/to/file:L12-L18
VERBATIM: exact lines copied from file
COST: <the failure mode, in one sentence>
FIX: 1-2 sentences describing the smallest surgical fix
```

## The builder contract

This file is the cache prefix of every builder prompt, so it is read top-down on every retry: short,
imperative, no negotiation. It is also the file that tells the writer what is out of bounds.

### Non-negotiable blocks

**1. Write scope.** Name the allowed folders or filename patterns. A builder that does not know the
jail will blunder into it and burn a round.

**2. One tranche, one idea.** The smallest independently revertable change. HAL's gate measures a
before and an after; two ideas in one diff make both numbers unreadable.

**3. The escape hatch, exactly spelled.** The engine and the queue look for a reply that starts with:

```
BLOCKED: <exact technical reason and the command or file that would unblock it>
```

Refusing loudly is a success. Faking a pass is the only failure mode nobody can see.

**4. The mechanical rules the checker enforces.** Per-file line endings preserved; `git diff HEAD`
rather than bare `git diff`; no rebuild while a gate is running; no dead helpers (a helper with zero
callers is a defect, not a convenience).

### Skeleton

```markdown
STRICT BUILDER CONTRACT (IMMUTABLE PREFIX):
1. WRITE SCOPE: edit only <allowed folders/prefixes>. Never touch <out of bounds>.
2. ONE TRANCHE, ONE IDEA: smallest independently revertable patch; never two ideas in one diff.
3. ZERO DEAD CODE: no helper or property without a caller.
4. HOT-PATH DISCIPLINE: <the allocation/locking rules of this codebase>.
5. PER-FILE LINE ENDINGS: preserve each file's existing CRLF or LF.
6. GIT ACCURACY: always `git diff HEAD`; never rebuild while a benchmark is running.
7. LEGAL ESCAPE HATCH: if a clean fix needs an out-of-scope edit, deleted user work or an impossible
   target, stop and start your reply with:
   BLOCKED: <exact reason and the command or file needed>
   Never fake results, stub checks, or weaken correctness.
```

## The invariants

The only file the builder never sees. It exists to stop a blind reviewer from calling a correct design
wrong, and to keep "CLEAN" falsifiable.

It needs four kinds of lines:

1. **Intentional quirks**, each with the reason it is intentional.
2. **What the numbers mean** — the machine's own noise floor, so a 2 ms "win" is not reported as one.
   Numbers only: a reviewer cannot infer a noise band from source.
3. **What is already deferred**, so a known cleanup does not come back as a new finding every round.
4. **Where the truth lives** — the artifact or profile that carries measurements, and what HAL
   recomputes from it.

### Skeleton

```markdown
# Trusted <project> Invariants — the target project (invisible to the builder)

This file is injected into the blind refuter/auditor only. The builder never sees or edits it.

- <Intentional quirk> is intentional because <reason>.
- <Measurement> is produced by <tool/instrument>, not by logging; <arithmetic invariant it obeys>.
- <Feature flag> disables <tier> completely; there is no fallback.
- <Known deferred cleanup>, deferred until <when>.
- Noise baseline on this machine (<run shape>): single-run p99 spread is <N> ms; p50 spread is <N> ms.
  Valid claims use 3-repeat medians or targeted phase deltas.
```

## Facts HAL cannot invent

Before the three files are worth anything, the outside agent has to hand over the facts that live
outside the repository. HAL reads them from the config and the profile; nobody can derive them from
source:

- repository path, and the allowed folders the builder may write;
- gate mode and its command (`godot_csharp`, `cargo_bench`, `generic_script`), plus seeds and repeats;
- the artifact path the gate writes, and what it contains;
- which measurements exist and how they are produced;
- the machine's noise baseline, measured, not guessed;
- known intentional quirks and deferred work;
- the models for author, refuter panel and chat, and whether the refuter panel has more than one.

## Self-check before handing the files over

- Would a finding without a `VERBATIM` quote be rejected by my rubric? It must be.
- Is there exactly one sentence that decides when `CLEAN` is allowed?
- Does `CLEAN` require the artifact, or can a reviewer bless an unmeasured change?
- Can the builder tell, from the contract alone, whether a file is out of bounds?
- Does the contract name the exact `BLOCKED:` form, or does it only ask for honesty?
- Does the invariants file contain a number with units, produced by this machine?
- Could a reviewer reading only these three files reject a correct optimisation as a defect? If yes,
  add the quirk.

`python -m hal check-specs` grades the three files against the mechanical parts of this page, and the
3-step review refuses to start while one of them is missing a required block (it names the file, the
issue and this page).

## Handing the files back to HAL

An agent that only reads this page can fill all six panes of `Prompts (.md Specs)` in one reply.
`Draft the specs (agent)` in the Prompts tab sends this page plus the repository facts above to the
chat backend, asks for one labelled block per artifact, and writes the blocks into `prompts/drafts/`.
The agent never touches the disk: the window shows a diff per file, and **Apply this file** /
**Apply all changed** is what writes a spec, after copying the current one into `prompts/history/`.

Reply with blocks, nothing else - no introduction, no summary:

```text
=== SPEC: auditor ===
<the auditor rubric, Markdown>
=== END ===

=== SPEC: builder ===
<the builder contract, Markdown>
=== END ===

=== SPEC: invariants ===
<the invariants, Markdown>
=== END ===
```

The three block names above are required; `system_auditor`, `system_builder` and `system_chat` are
optional and fill panes 4-6. A reply with prose outside a block, an unknown name, a repeated name, an
unclosed block, or an empty body is rejected whole - half-applied specs are worse than no specs - and
the log names the first issue. Applying a draft consumes it, and `python -m hal check-specs` runs again
automatically so the pane tells you whether the new file passes.

A finished 3-step review feeds the same three files: the review drawer shows each file's critique and
a proposed rewrite, `Send to prompts` copies that rewrite into the matching pane (nothing is written
until you press Save .md), and `reviews/<stamp>.json` keeps the critiques next to the rewrites that
answered them.
