# Contributing to DEPTH ZERO

Thanks for helping improve DEPTH ZERO.

## Ground Rules

- Keep the terminal/sci-fi visual identity intact unless a design change is explicitly scoped.
- Prefer extending existing systems (flags, tracks, scenarios, chips, overlays) over introducing parallel systems.
- Keep changes focused and reviewable.

## Branching

- Base branch: `main`
- Create feature branches for work:
  - `feat/<short-topic>`
  - `fix/<short-topic>`
  - `docs/<short-topic>`

## Commit Messages

Use concise, typed commits:

- `feat: add stage boss variant for stage 4`
- `fix: prevent timer desync after manual override`
- `docs: update controls section in readme`

## Pull Request Checklist

- Changes are scoped to the stated purpose.
- No unrelated files are modified.
- Gameplay changes are explained with expected player impact.
- New flags/tracks/arcs are integrated with existing eulogy or logs where relevant.
- Documentation is updated when behavior changes.

## Manual QA Expectations (Gameplay Changes)

Run a quick smoke pass before opening a PR:

1. Start a new run and clear at least 3 crises.
2. Verify no stuck timers, overlays, or action buttons.
3. Validate event log and consequence chips still update.
4. Verify game-over and restart flow.
5. Re-check keyboard controls (`1`-`4`, `R`, `Space`, `C`, `M`, `Enter`, `Esc`).

If your change affects story arcs or special crises, run enough stages to trigger them and include notes in the PR.

## Reporting Issues

- Use clear reproduction steps.
- Include expected vs actual result.
- Include browser/version and screenshots when UI-related.

## Code of Conduct

By participating, you agree to the [Code of Conduct](CODE_OF_CONDUCT.md).
