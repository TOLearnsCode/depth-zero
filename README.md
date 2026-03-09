# DEPTH ZERO

DEPTH ZERO is a high-pressure browser roguelike where you direct Hadal-6 station through cascading emergencies under extreme depth stress. Every choice can alter crew trust, mission direction, and late-run outcomes.

## Highlights

- Crisis-driven gameplay with escalating severity, complications, and scheduled fallout.
- Story tracks (`trust`, `drill`, `signal`) that shape scenarios, dialogue, and endings.
- Mutiny and impostor arcs with delayed reveals and branching consequences.
- Tactile action gates (hold-to-act, key sequence override, grid calibration).
- Crew relationships, downtime interactions, and role-based clutch moments.
- End-run blackbox timeline, AI archetype eulogy, badges, and shareable final log card.

## Gameplay Loop

1. Review active crisis and station state.
2. Choose one of four actions under time pressure.
3. Resolve immediate effects and delayed echoes.
4. Enter downtime for chatter, micro-choices, and forecasting.
5. Survive five crises per stage and push deeper.

The game is tuned around: anticipation -> hard choice -> reveal -> reward -> next hook.

## Controls

- `1`-`4`: Select crisis actions.
- Hold (`mouse` or `1`-`4` key) on hold-gated actions until completion.
- Type override sequence on key-sequence gates.
- Click highlighted targets on grid-calibration gates.
- `R`: Continue from rewards overlay.
- `Space`: Continue stage/death overlay.
- `C`: Open crew overlay (when allowed).
- `M`: Toggle map overlay.
- `Enter`: Start/restart run.
- `Esc`: Return to title from game-over or close overlays.

## Run Locally

This is a vanilla JS browser project (no build step required).

```bash
python3 -m http.server 3000
```

Open:

- [http://localhost:3000](http://localhost:3000)

## Project Architecture

- `gameState.js`: Single source of truth for run state, tracks, crew, flags, meta upgrades, persistence.
- `crisisEngine.js`: Crisis generation, action schemas, story scenario logic, resolution effects.
- `ui.js`: DOM rendering, game flow, input handling, overlays, audio, and visual feedback.
- `index.html`: Main UI structure and styling for terminal-like presentation.

## Deployment

Deployment is configured for Vercel via `vercel.json`:

- Clean URLs enabled.
- Global cache-control header currently set to `public, max-age=3600`.

## Roadmap (Near-Term)

- Additional stage boss variety and arc payoff scenes.
- More conditioned downtime dialogue packs.
- Balance passes on override mini-game rates and risk/reward clarity.
- Expanded post-run analytics and timeline explainability.

## Contributing and Policies

- Contribution guide: [CONTRIBUTING.md](CONTRIBUTING.md)
- Code of conduct: [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
- Security policy: [SECURITY.md](SECURITY.md)
- Changelog: [CHANGELOG.md](CHANGELOG.md)

## License

MIT. See [LICENSE](LICENSE).
