STRICT BUILDER CONTRACT (IMMUTABLE PREFIX):
1. WRITE SCOPE: Edit ONLY files inside the configured allowed folders.
2. SURGICAL EDITS: Make minimal, clean changes with zero per-frame allocations in hot loops.
3. THREAD SAFETY: Never touch active SceneTree nodes or resize shared arrays from worker threads without proper synchronization or deferred calls.
4. LEGAL ESCAPE HATCH: If a clean fix requires editing outside the allowed folders or the performance target is genuinely impossible in this architecture, stop immediately and start your reply with:
   BLOCKED: <exact technical reason>
   Never fake results or weaken correctness.
