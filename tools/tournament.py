"""Play local bot-vs-bot games and score each bot by supply centers.

A *player* is any function ``f(game, power) -> list of order strings``. Name one
on the command line as ``module:function``, ``search[:candidates:rollouts:depth]``
for lookahead search (``tactical[...]`` adds attack and defense plans),
``weights:<file.json>`` for DumbBot with tuned weights, or
a built-in: ``dumbbot``, ``random`` (a random legal order for every unit) or ``hold``.

The field is every power playing DumbBot except the seats you give the
challenger. Seats rotate across games, so the challenger plays each power
equally often and no start position favors it.

    python -m tools.tournament --challenger random --games 7 --years 15
    python -m tools.tournament --challenger mymodule:choose --games 14 --jobs 4
"""
import argparse
import importlib
import random
import sys
from concurrent.futures import ProcessPoolExecutor

from diplomacy import Game

POWERS = ['AUSTRIA', 'ENGLAND', 'FRANCE', 'GERMANY', 'ITALY', 'RUSSIA', 'TURKEY']


def dumbbot(game, power):
    from cpu_bot.strategy import choose_orders
    return choose_orders(game, power)


def random_legal(game, power):
    """One random legal order per unit (builds, disbands and retreats included)."""
    possible = game.get_all_possible_orders()
    state = game.powers[power]
    if game.phase_type == 'A':
        count = len(state.centers) - len(state.units)
        homes = [loc for loc in state.homes if possible.get(loc)]
        if count > 0:
            random.shuffle(homes)
            return [random.choice(possible[loc]) for loc in homes[:count]]
        units = list(state.units)
        random.shuffle(units)
        return [unit + ' D' for unit in units[:-count]]
    units = state.retreats if game.phase_type == 'R' else state.units
    return [random.choice(possible[unit.split()[1]]) for unit in units
            if possible.get(unit.split()[1])]


def hold(game, power):
    if game.phase_type != 'M':
        return dumbbot(game, power)
    return [unit + ' H' for unit in game.powers[power].units]


BUILTIN = {'dumbbot': dumbbot, 'random': random_legal, 'hold': hold}


def load_player(name):
    if name in BUILTIN:
        return BUILTIN[name]
    kind, *settings = name.split(':')
    if kind in ('search', 'tactical'):
        # search[:candidates:rollouts:depth]; tactical adds deliberate attack and defense plans
        from cpu_bot.lookahead import make_player
        return make_player(*(int(part) for part in settings), tactics=kind == 'tactical')
    if name.startswith('weights:'):
        from cpu_bot.tuned import player_from_file
        return player_from_file(name[len('weights:'):])
    module, _, function = name.partition(':')
    return getattr(importlib.import_module(module), function)


def play_game(challenger, seats, years, seed):
    """Return {power: centers} after ``years`` game years or an earlier win."""
    random.seed(seed)
    players = {power: load_player(challenger if power in seats else 'dumbbot')
               for power in POWERS}
    game = Game()
    last_year = 1901 + years - 1
    while not game.is_game_done:
        year = int(game.get_current_phase()[1:5]) if game.get_current_phase()[0] in 'SFW' else 0
        if year > last_year:
            break
        for power in POWERS:
            state = game.powers[power]
            if state.units or state.centers:
                game.set_orders(power, players[power](game, power))
        game.process()
    return {power: len(game.get_centers(power)) for power in POWERS}


def run(challenger, games, years, jobs, seed, seats_per_game=1):
    """Rotate the challenger through the seven powers; return per-game results."""
    work = []
    for index in range(games):
        first = index % len(POWERS)
        seats = {POWERS[(first + step) % len(POWERS)] for step in range(seats_per_game)}
        work.append((challenger, seats, years, seed + index))
    with ProcessPoolExecutor(max_workers=jobs) as pool:
        results = list(pool.map(play_game, *zip(*work)))
    return [(seats, centers) for (_, seats, _, _), centers in zip(work, results)]


def summarize(games):
    """Average centers per challenger seat and per field seat, plus wins."""
    mine, field, wins = [], [], 0
    for seats, centers in games:
        for power, count in centers.items():
            (mine if power in seats else field).append(count)
        wins += any(centers[power] >= 18 for power in seats)
    average = lambda values: sum(values) / len(values) if values else 0.0
    return {'games': len(games), 'challenger_avg': average(mine), 'field_avg': average(field),
            'challenger_wins': wins, 'challenger_eliminated': sum(count == 0 for count in mine)}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--challenger', default='dumbbot')
    parser.add_argument('--games', type=int, default=7)
    parser.add_argument('--years', type=int, default=15)
    parser.add_argument('--jobs', type=int, default=2)
    parser.add_argument('--seed', type=int, default=0)
    parser.add_argument('--seats', type=int, default=1, help='seats the challenger plays per game')
    args = parser.parse_args(argv)
    games = run(args.challenger, args.games, args.years, args.jobs, args.seed, args.seats)
    for seats, centers in games:
        print(' '.join(f'{power[:3]}={centers[power]}' + ('*' if power in seats else '') for power in POWERS))
    print({key: round(value, 2) if isinstance(value, float) else value
           for key, value in summarize(games).items()})
    return 0


if __name__ == '__main__':
    sys.exit(main())
