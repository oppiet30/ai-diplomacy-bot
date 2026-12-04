# AGENTS.md

One-shot Python bot for Classic no-press webDiplomacy. It fetches a position, picks
orders with Ollama (movement only) or a local CPU strategy, then exits. There is no
build step, linter, or typechecker; the only dependency is pinned `diplomacy==1.1.2`.
CI tests Python 3.11–3.15. Run everything from the repository root.

## Commands

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt

.venv/bin/python -m compileall -q ai_bot cpu_bot
.venv/bin/python -m unittest discover -s tests/cpu -v    # ~30s
.venv/bin/python -m unittest discover -s tests/ai -v
.venv/bin/python -m unittest discover -s tests/rules -v  # DATC + scenarios, <1s
```

Single test (cpu/ai suites), or a name filter (any suite):

```bash
.venv/bin/python -m unittest tests.cpu.test_convoys.ConvoyPathTests.test_convoy_and_convoyed_move
.venv/bin/python -m unittest discover -s tests/rules -k Scenario
```

`tests/rules` modules import each other as top-level modules (e.g. `test_scenarios`
imports `compare_engines`), so always use `discover -s tests/rules`; some dotted
module paths fail.

Bot runs once and exits. Dry-run is the default; only `--submit` writes orders:

```bash
.venv/bin/python -m ai_bot --config <private.json>
.venv/bin/python -m ai_bot --config <private.json> --submit
```

`tests.yml` runs compileall plus the cpu and ai suites. The rules suite and
`tests/rules/compare_engines.py` run in `adjudicator-compatibility.yml`, which needs
PHP and a disposable MariaDB on loopback port 3307 (see `docs/ADJUDICATOR_CHECKS.md`).

## Architecture

- `ai_bot/__main__.py` is the entry point; it builds an `ai_bot.player.Player` and
  passes it to `cpu_bot.client.run`. The selector contract is
  `f(game, power) -> list[str]` (optional `begin_turn` / `submitted` hooks), shared
  with `tools/tournament.py`.
- `cpu_bot/client.py` loops over `api_keys` seats and `game_ids`, fetches the private
  player context and public JSON, builds a `Board`, calls the seat selector, then
  dry-runs or submits. It saves with `ready: No`, verifies the server's echoed rows via
  `orders_match`, and only then marks ready. Private API keys are never sent for public
  files. If movement orders are not saved, DumbBot orders are retried once unless
  `fallback_to_dumbbot` is `false`; that setting also causes fail-closed (no orders),
  and it does not affect the DumbBot retreat/build baseline.
- `cpu_bot/board.py` is the only webDiplomacy-territory-ID ↔ engine-order-string
  boundary. It rebuilds the engine `Game` and emits `convoyPath` fleet chains; the
  server does not echo `convoyPath`, so verification must not require it.
- Seats can select DumbBot variants: default selector, `dumbbot_weights` (tuned file via
  `cpu_bot/tuned.py`), or `search_seats` (lookahead in `cpu_bot/lookahead.py` /
  `tactics.py`). A seat cannot be in both `dumbbot_weights` and `search_seats`.
- Ollama is asked for movement orders only; retreats and builds use DumbBot.
  `ai_bot/player.py` validates against engine legal orders, `coordination.py` repairs or
  rejects conflicting own-unit plans, and `feedback.py` writes
  `<config-stem>.feedback.private.json` beside the private config (dry-runs never update
  it; delete it to reset memory).
- DumbBot is the vendored
  `diplomacy_research/players/rulesets/dumbbot_ruleset.py`, loaded by path through
  `cpu_bot/strategy.py`. Never edit the vendored file; `cpu_bot/fast_factors.py`
  replaces its `calculate_factors` on each loaded copy and must produce identical
  results (covered by `tests/cpu/test_fast_factors.py`).
- `run` seeds `random` from game/country/turn/phase so reruns are deterministic. The
  search player restores the global random state afterward; preserve this when touching
  randomness.

## Testing and safety

- Never point tests or experiments at production games/accounts. Use fixtures and the
  local HTTP test server. `snapshot()` and `byname()` in `tests/cpu/test_bot.py` build
  fake server contexts from `tests/cpu/fixtures/classic.json`.
- Keep private configuration outside the repo. `.gitignore` excludes `config*.json`
  (except `config.example.json`) and `*.private.json`. Never send API keys, private
  config, or raw player messages to Ollama; startup deliberately hides config-parsing
  exceptions because they can contain fragments.
- Preserve third-party licenses and copyright headers (`THIRD_PARTY/`, ruleset header).
- Work on a branch and open a PR. AI-assisted commits need an attribution trailer (see
  `CONTRIBUTING.md`) and should state testing limitations. Passing tests do not measure
  strategic strength.

## Local simulation tools

No server or API keys; they play on the Python engine:

```bash
.venv/bin/python -m tools.tournament --challenger search --games 42 --years 8 --jobs 4
.venv/bin/python -m tools.tune --out <directory> --generations 20 --jobs 4
```

Challengers: `dumbbot`, `random`, `hold`, `search[:candidates:rollouts:depth]`,
`tactical[:...]`, `weights:<file.json>`, or `module:function`. Scores are noisy:
compare against `--challenger dumbbot` with the same `--seed`, and distrust small gaps.
`tools.tune` resumes when rerun with the same `--out`; confirm results on a fresh seed.

`CLAUDE.md` contains overlapping guidance for Claude Code; keep both accurate when
changing commands or architecture.
