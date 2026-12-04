# Merge gate (CR-2026-0430)
- Required check: gate (lints, trials, replay, tests).
- Canries: plain 004, IF NOT EXISTS, overlap 0. Each must fail.
- Keep 2M rows: at 200k the plain build passed (60ms)
- Red trial = real lock, trust it over lint: volatile defaults rewrite.
- Next: compose hardening, with this gate required