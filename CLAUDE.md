# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

Run everything from the repository root. There is no build step or linter.

```bash
python3 -m venv .venv        # any Python from 3.11 to 3.15
.venv/bin/python -m pip install -r requirements.txt

.venv/bin/python -m unittest discover -s tests/cpu -v
.venv/bin/python -m unittest discover -s tests/ai -v
.venv/bin/python -m unittest discover -s tests/rules -v    # DATC cases and shared scenarios
.venv/bin/python -m compileall -q ai_bot cpu_bot

# One test (cpu and ai suites), or a name filter (any suite)
.venv/bin/python -m unittest tests.cpu.test_convoys.ConvoyPathTests.test_convoy_and_convoyed_move
.venv/bin/python -m unittest discover -s tests/rules -k Scenario
```

`tests/rules` modules import each other as top-level modules, so run them through `discover -s tests/rules`, not by dotted name.

CI has two workflows. `tests.yml` runs compileall and the cpu and ai suites on Python 3.11 to 3.15. `adjudicator-compatibility.yml` runs the rules suite, then `tests/rules/compare_engines.py` against a pinned webDiplomacy revision; that comparison needs PHP and a disposable MariaDB on loopback port 3307 (see `docs/ADJUDICATOR_CHECKS.md`).

```bash
.venv/bin/python -m ai_bot --config <private.json>            # dry run (default)
.venv/bin/python -m ai_bot --config <private.json> --submit   # writes orders to the server

# Local games on the Python engine: no server or API keys
.venv/bin/python -m tools.tournament --challenger search --games 42 --years 8 --jobs 4
.venv/bin/python -m tools.tune --out <directory> --generations 20 --jobs 4
```

Tournament scores are noisy: compare against `--challenger dumbbot` with the same `--seed`.

## Architecture

The bot plays Classic no-press webDiplomacy games. It runs once and exits (cron). `ai_bot/__main__.py` is the entry point and calls `cpu_bot.client.run` with an `ai_bot.player.Player` as the order selector.

- `cpu_bot/client.py` loops over every `api_keys` seat and `game_ids` entry: fetch the player context and public JSON files, build a `Board`, call the seat's selector, translate the orders, then dry-run or submit. Submission saves with `ready: No`, checks the server's echoed rows with `orders_match`, and only then marks ready. If movement orders are not saved, DumbBot's orders are tried once unless `fallback_to_dumbbot` is false. Private API keys are never sent when fetching public files.
- `cpu_bot/board.py` is the only boundary between webDiplomacy (numeric territory IDs) and the `diplomacy==1.1.2` engine (order strings). It rebuilds an engine `Game` from the public files and converts orders back into API rows, including the `convoyPath` fleet chain the server requires for convoy-related orders. The server does not echo `convoyPath`.
- An order selector is any `f(game, power) -> list of order strings`, with optional `begin_turn` and `submitted` hooks. The same signature is used by the tournament tool. A seat uses the default selector, tuned weights (`dumbbot_weights`, `cpu_bot/tuned.py`) or lookahead search (`search_seats`, `cpu_bot/lookahead.py` and `cpu_bot/tactics.py`).
- DumbBot is the vendored `diplomacy_research/players/rulesets/dumbbot_ruleset.py`, loaded by file path through `cpu_bot/strategy.py`. `cpu_bot/fast_factors.py` replaces its `calculate_factors` on each loaded copy and must give identical results; leave the vendored file unedited.
- `ai_bot` asks Ollama for movement orders only; retreats and builds use DumbBot. `player.py` validates the reply against the engine's legal orders, `coordination.py` rejects or repairs conflicting own-unit plans, and `feedback.py` keeps previous-turn memory in a `.feedback.private.json` file beside the private config.
- `run` seeds `random` from game, country, turn and phase so that reruns make the same choices; the search player restores the global random state after searching.

Configuration is validated in `validate_config` (`cpu_bot/client.py`), `ai_bot/__main__.py` (`fallback_to_dumbbot`) and `ai_bot/ollama.py` (the `ollama` block). `config.example.json` shows the shape, and `README.md` documents the settings.

## Rules for changes

- Test with fixtures or isolated local servers, never production games. `snapshot()` and `byname()` in `tests/cpu/test_bot.py` build a fake server context from an engine `Game` using `tests/cpu/fixtures/classic.json`.
- Private configuration stays outside the repository (`config*.json` other than the example, and `*.private.json`, are ignored). Never send API credentials or raw player messages to Ollama.
- Keep the third-party license and copyright notices (`THIRD_PARTY/`, the ruleset header).
- Work on a branch and open a pull request. AI-assisted commits should carry an attribution trailer (see `CONTRIBUTING.md`) and describe testing limitations.
