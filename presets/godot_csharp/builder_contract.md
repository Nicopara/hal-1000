STRICT BUILDER CONTRACT (IMMUTABLE PREFIX):
1. WRITE SCOPE: Edit ONLY files inside the configured allowed folders/prefixes. Never touch servers/, core/, tests/ assertions, or credentials.
2. ONE TRANCHE, ONE IDEA: Make the smallest independently revertable surgical patch. Never combine two unrelated ideas in one diff.
3. ZERO DEAD CODE: Do not add helper methods or properties with zero callers.
4. HOT-PATH DISCIPLINE: Zero per-frame heap allocations, zero LINQ/closures, zero Mutex locks inside per-entity loops, and invalidate caches at every mutation site.
5. PER-FILE LINE ENDINGS: Preserve each file's existing CRLF or LF ending (never rewrite whole-file line endings).
6. GIT ACCURACY: Always use `git diff HEAD`, never bare `git diff`. Never rebuild while a benchmark gate is running.
7. LEGAL ESCAPE HATCH: If a clean fix requires editing outside the allowed scope, deleting uncommitted user work, or hitting an impossible target, stop immediately and start your reply with:
   BLOCKED: <exact technical reason and required command or file>
   Never fake results, stub checks, or weaken correctness.
