# Trusted Game Invariants — <your project> (Invisible to Builder)

This file is injected into the blind refuter/auditor ONLY. The builder never sees or edits it.

Replace the examples below with the rules a reviewer must hold your project to, and delete the ones
that do not apply. Keep every rule checkable from the code or from the gate artifact: an invariant
nobody can verify is noise to the auditor.

- `<PhaseProfiler>` is allocation-free and records every tick; `samples + skipped == phaseTicks` is enforced by the external gate.
- `<FeatureFlag>=0` disables `<optional system>` completely (there is no fallback path).
- `<KnownQuirk>` is a deliberate exception: it must not be "fixed" by a performance task.
- Noise baseline on the reference machine (30 s, 1080p tours): single-run p99 spread is about `<n>` ms; p50 spread is about `<n>` ms. Valid claims must use 3-repeat medians or targeted phase deltas.
