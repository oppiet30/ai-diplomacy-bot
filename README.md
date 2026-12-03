# ai-diplomacy-bot

An experimental CPU-friendly Ollama player for a private webDiplomacy installation.
Python fetches a Classic no-press position, asks your local model for orders, validates
every order against the engine's legal choices, and optionally submits through the
existing webDiplomacy API. No hosted AI API or OpenAI billing is required.

## First version

- Ollama selects movement orders; the proven DumbBot handles retreats and builds.
- Malformed, incomplete, duplicate, foreign-unit or illegal model orders are rejected.
- Model timeouts/errors use DumbBot fallback by default; disable fallback to send nothing
  on a movement-model failure. This option does not disable baseline retreat/build handling.
- Dry-run is the default. Only explicit game IDs are processed; ready, finished,
  paused, processing and unsupported positions are skipped by the inherited adapter.
- Submission rechecks the phase, saves unready, verifies returned orders, then marks ready.
- Model plans also reject conflicting own moves, blocked friendly destinations, direct
  swaps, and supports/convoys that contradict the selected own-unit order. These are
  strategy checks; the engine's legal orders and adjudication rules are unchanged.
  Rejected plans use the existing validated DumbBot fallback (or fail closed when
  fallback is disabled). DumbBot's own strategy is unchanged.
- The CLI remembers the last four confirmed movement submissions of each seat in a
  `.feedback.private.json` file beside the private config. The next movement season
  receives the submitted orders, destination-occupancy observations, center changes
  and a list of moves whose unit is still where it started, with how many turns in a
  row each was ordered. A move that has failed twice in a row may only be retried
  with more of the seat's own support than last time. If no unit can add that, the
  move is not offered to the model; if the model retries it without the support, it
  is asked once more without that move (a second Ollama call). DumbBot's suggestion
  and the fallback hold such a unit instead. After a turn off, the move is allowed
  again. Dry-runs never update the file.
  Delete that file to reset memory. Missing, corrupt or stale feedback is ignored.
- No trained research weights, datasets or player messages are bundled or sent to Ollama.

Legal orders are not necessarily good strategy. This has not been benchmarked against
DumbBot or tested on Dell/Ollama. Complete convoy-route validation and negotiation are not supported
as dedicated planning features. Use a separate test game, not Game 6's working scheduler.

## Install on Dell (outside Apache's document root)

```bash
git clone https://github.com/oppiet30/ai-diplomacy-bot.git
cd ai-diplomacy-bot
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

Python 3.11, 3.12 and 3.14 are tested. If using 3.11 or 3.12, substitute that interpreter
in the virtual-environment command above. Do not install the original diplomacy-research training stack.

## Private configuration

Copy `config.example.json` to `~/.config/ai-diplomacy-bot.json`, restrict its permissions
to 600, and edit it locally. Keep credentials outside the repository and web root.
Use the exact model tag shown by `ollama list`; no model is downloaded automatically.
For remote Ollama, set `ollama.url` to the OptiPlex's reachable LAN address on port 11434.
Optional `ollama.num_ctx` (default 16384) sets the context window; raise it if Ollama reports the prompt is too long, and raise `timeout_seconds` if requests time out.
Allow only trusted LAN clients to reach Ollama; do not expose its unauthenticated API
to the internet. HTTP on a trusted LAN is supported but does not encrypt API credentials
sent to webDiplomacy; use HTTPS when it is configured.

`game_ids: []` is intentionally inert. Create a separate Classic no-press test game,
join a bot account, and add that game's ID. Start with one account and review a dry-run:

```bash
.venv/bin/python -m ai_bot --config ~/.config/ai-diplomacy-bot.json
```

Only after reviewing the choices, opt in to submission:

```bash
.venv/bin/python -m ai_bot --config ~/.config/ai-diplomacy-bot.json --submit
```

The program runs once and exits. It may query Ollama during a dry-run but makes no
order writes. Use the existing DumbBot separately; do not run two schedulers for the
same account/game. Multiple sequential model calls may take more than five minutes
on a CPU, so benchmark before scheduling. The server's gamemaster still advances turns.

## Diagnosing rejected Ollama orders

The bot logs the specific `ModelError` category (such as missing orders,
illegal orders, coordination conflicts, or Ollama timeout) with the game power
and phase. It does **not** log raw model output, API keys, or configuration
secrets.

`fallback_to_dumbbot` defaults to `true`. When enabled, a rejected movement
plan uses the independently validated DumbBot orders. When set to `false`,
the bot logs the reason and submits **no** orders; this preserves the
intentional fail-closed setting. To enable fallback, edit the **private**
configuration file outside the repository:

```json
"fallback_to_dumbbot": true
```

Do not run a second scheduler for the same game. Test with a separate game
and a dry-run before enabling live submission. If a live game repeatedly
reports `Model failed validation; no orders submitted`, inspect its private
`fallback_to_dumbbot` setting and the new validation reason in the logs.

## Tuned DumbBot seats

`dumbbot_weights` maps a seat label from `api_keys` to a weights file made by
`tools/tune.py`. A seat named there plays DumbBot with those weights and makes
no Ollama call; every other seat is unchanged, so a tuned seat can play beside
model seats in the same game:

```json
"dumbbot_weights": {"bot1": "~/ai-diplomacy-bot-tuning/best.json"}
```

The file maps ruleset constants to multipliers (see `cpu_bot/tuned.py` for the
names). A missing or invalid file stops the run before any order is sent.
The fallback used when a model plan is rejected is still the standard DumbBot.

## Lookahead search seats

A seat named in `search_seats` plays DumbBot with lookahead search and makes no
Ollama call. It tries a few variants of DumbBot's plan by playing each one
forward in a copy of the game, and submits the best. `{}` uses the defaults:

```json
"search_seats": {"bot2": {}}
```

The settings are all optional:

| Setting | Default (max) | What it does | Raising it |
| --- | --- | --- | --- |
| `candidates` | 4 (20) | Number of plans compared: DumbBot's plan plus variants that each change one unit's order. `1` is plain DumbBot. | Tries more alternatives |
| `rollouts` | 2 (10) | Number of different guesses at the opponents' orders that every plan is tested against. | Makes the choice depend less on one lucky guess |
| `depth` | 2 (4) | Number of movement turns each plan is played forward, counting the current one. | Looks further ahead, but later turns rest on more guesswork |
| `tactics` | `false` | Also offers deliberately built attack and defense plans as candidates, ahead of the random variants. | `true` played much better in local games |

For example:

```json
"search_seats": {"bot2": {"candidates": 8, "rollouts": 3}}
```

A movement turn takes about a second or less at the defaults on a small CPU, and
the time grows roughly with `candidates` x `rollouts` x `depth`. In 60-game runs,
8 candidates played better than 4 (5.42 against 4.90 centers) and 8 candidates
with 4 rollouts better still (5.77); a depth of 3 did not help. Retreats and
builds always use DumbBot.

A seat cannot also be in `dumbbot_weights`. In local 8-year games against six
DumbBot opponents (102 games) the search seat averaged 5.07 centers against
3.62 for plain DumbBot; the search assumes opponents play DumbBot, so expect a
smaller edge against other players.

With `tactics`, units are coordinated on purpose: a move into a center with the
support its defense calls for, or cover for a threatened center. In 60 more
games with the same seed, 4 candidates averaged 6.32 centers with tactics
against 4.90 without, and 8 candidates 7.35 against 5.42. For example:

```json
"search_seats": {"bot2": {"candidates": 8, "tactics": true}}
```

## Local tournaments and tuning

These tools play games on the local `diplomacy` engine. They do not contact
webDiplomacy and need no API keys. Run them from the repository root.

Score one challenger seat against six DumbBot seats; the challenger rotates
through all seven powers:

```bash
.venv/bin/python -m tools.tournament --challenger search --games 42 --years 8 --jobs 4
```

A challenger is `dumbbot`, `random`, `hold`, `search[:candidates:rollouts:depth]`,
`tactical[:candidates:rollouts:depth]` (search with `tactics`),
`weights:<file.json>` or your own `module:function` taking `(game, power)` and
returning order strings. Scores are noisy: compare against `dumbbot` using the
same `--seed`, and distrust small gaps from a few dozen games.

Tune DumbBot's weights by random hill climbing (rerunning with the same `--out`
resumes):

```bash
.venv/bin/python -m tools.tune --out ~/ai-diplomacy-bot-tuning --generations 20 --jobs 4
```

Confirm any result on a fresh `--seed` before using it. Two tuning runs (20 and
30 generations) found no measurable improvement over the standard weights.

## Tests and GitHub runners

```bash
.venv/bin/python -m unittest discover -s tests/cpu -v
.venv/bin/python -m unittest discover -s tests/ai -v
```

GitHub-hosted runners test Python 3.11, 3.12 and 3.14 on pushes, PRs and manual dispatch.
All tests are isolated: mocked Ollama, engine fixtures, and a local HTTP test server.
They never access real accounts, Dell or the OptiPlex. No self-hosted runner is needed.

## Attribution

`cpu_bot/`, its baseline tests and Classic fixture are adapted from
`oppiet30/diplomacy-bot`'s `feature/cpu-webdip-bot` branch, including retreat and
empty-phase fixes. The DumbBot ruleset originated in Philip Paquette's MIT-licensed
diplomacy-research project; its original notices remain in the file and the original
project license is in `THIRD_PARTY/diplomacy-bot-LICENSE`. This repository does not
redistribute restricted trained model weights or datasets.

AI-assisted implementation: Codex. Review changes and run the tests before deployment.
