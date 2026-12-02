"""Tune DumbBot's weights by random hill climbing against the tournament harness.

Each generation changes a few weight multipliers at random. The candidate and
the current best play the same seeds (same dice, same rotation of seats); the
candidate replaces the best only if it scores more centers. Scores are noisy,
so the best is re-scored on fresh seeds every generation and a win needs
``--margin`` extra centers. Confirm a finished run with many fresh games:

    python -m tools.tournament --challenger weights:out/best.json --games 70 --jobs 4

Progress is written to ``<out>/log.jsonl`` and the best weights to
``<out>/best.json``; rerunning with the same ``--out`` resumes.
"""
import argparse
import json
import math
import random
import sys
from pathlib import Path

from cpu_bot.tuned import TUNABLE
from tools.tournament import run, summarize

LOW, HIGH = 0.2, 5.0


def mutate(weights, rng, count, sigma):
    """Return a copy with ``count`` multipliers scaled by a log-normal factor."""
    child = dict(weights)
    for name in rng.sample(TUNABLE, count):
        child[name] = min(HIGH, max(LOW, child[name] * math.exp(rng.gauss(0, sigma))))
    return child


def score(weights, directory, label, games, years, jobs, seed):
    path = Path(directory) / f'{label}.json'
    path.write_text(json.dumps(weights), encoding='utf-8')
    return summarize(run(f'weights:{path}', games, years, jobs, seed))['challenger_avg']


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--out', required=True, help='directory for best.json and log.jsonl')
    parser.add_argument('--generations', type=int, default=20)
    parser.add_argument('--games', type=int, default=14, help='games per score')
    parser.add_argument('--years', type=int, default=8)
    parser.add_argument('--jobs', type=int, default=4)
    parser.add_argument('--changes', type=int, default=3, help='weights changed per generation')
    parser.add_argument('--sigma', type=float, default=0.3, help='size of a change (log scale)')
    parser.add_argument('--margin', type=float, default=0.0)
    parser.add_argument('--seed', type=int, default=1)
    args = parser.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    best_path, log_path = out / 'best.json', out / 'log.jsonl'
    best = json.loads(best_path.read_text()) if best_path.exists() else {}
    best = {name: best.get(name, 1.0) for name in TUNABLE}
    done = sum(1 for _ in log_path.open()) if log_path.exists() else 0
    rng = random.Random(args.seed + done)

    for generation in range(done, args.generations):
        seed = args.seed * 100000 + generation * 1000
        candidate = mutate(best, rng, args.changes, args.sigma)
        base = score(best, out, 'incumbent', args.games, args.years, args.jobs, seed)
        trial = score(candidate, out, 'candidate', args.games, args.years, args.jobs, seed)
        accepted = trial > base + args.margin
        if accepted:
            best = candidate
            best_path.write_text(json.dumps(best, indent=1), encoding='utf-8')
        with log_path.open('a', encoding='utf-8') as log:
            log.write(json.dumps({'generation': generation, 'incumbent': round(base, 3),
                                  'candidate': round(trial, 3), 'accepted': accepted}) + '\n')
        print(f'gen {generation}: best {base:.2f} candidate {trial:.2f} {"ACCEPTED" if accepted else "kept best"}', flush=True)
    best_path.write_text(json.dumps(best, indent=1), encoding='utf-8')
    return 0


if __name__ == '__main__':
    sys.exit(main())
