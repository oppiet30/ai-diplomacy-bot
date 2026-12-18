"""Lookahead search on top of DumbBot, with no training and no GPU.

For a movement phase it builds a few candidate plans: DumbBot's own plan and
variants that change one unit's order to another legal order. Each candidate is
played forward in a copy of the game, with every other power playing DumbBot,
for ``depth`` movement phases (plus the retreats and builds in between). The
plan with the best average result is submitted. Every candidate faces the same
opponent moves and the same dice in each rollout, so a difference between
candidates comes from the plan and not from luck. Other phases use DumbBot.
"""
import random

from diplomacy import Game

from .strategy import choose_orders
from .tactics import tactical_plans


def clone(game):
    """A fast, independent copy (deepcopy of a Game takes about 0.4 s; this takes 2 ms)."""
    copy = Game()
    copy.set_state(game.get_state())
    return copy


def value(game, power):
    """Supply centers matter most; units are a small tie-breaker."""
    return len(game.get_centers(power)) + 0.2 * len(game.get_units(power))


def hold_orphans(plan, possible):
    """Hold every own support or convoy whose own target no longer does what it names.

    A random change to one unit's order can leave a supporter backing a move or a
    hold that the unit no longer makes. Such a support does nothing, so the unit
    would waste its turn; holding is the honest version of the same plan.
    """
    orders = {' '.join(order.split()[:2]): order for order in plan}
    moving = {unit.split()[1][:3]: order.split() for unit, order in orders.items()}
    for unit, order in list(orders.items()):
        words = order.split()
        if words[2] not in ('S', 'C') or words[4][:3] not in moving:
            continue
        target = moving[words[4][:3]]
        if target[0] != words[3]:
            continue
        if len(words) == 5:
            matches = target[2] != '-'
        else:
            matches = target[2] == '-' and target[3][:3] == words[6][:3]
            if words[2] == 'C':
                matches = matches and 'VIA' in target
        if not matches and f'{unit} H' in possible.get(words[1], []):
            orders[unit] = f'{unit} H'
    return [orders[' '.join(order.split()[:2])] for order in plan]


def candidate_plans(game, power, base, count, rng, tactics=False):
    """The base plan plus variants that change one unit's order to another legal one.

    With ``tactics``, deliberate attack and defense plans come first, leaving at
    least one slot for a random variant when there is room.
    """
    possible = game.get_all_possible_orders()
    plans = [list(base)]
    if tactics:
        plans += tactical_plans(game, power, base, count - (2 if count >= 3 else 1))
    seen = {tuple(plan) for plan in plans}
    for _ in range(count * 6):
        if len(plans) >= count:
            break
        index = rng.randrange(len(base))
        words = base[index].split()
        unit = ' '.join(words[:2])
        alternatives = [order for order in possible.get(words[1], [])
                        if order.startswith(unit + ' ') and order != base[index]]
        if not alternatives:
            continue
        plan = list(base)
        plan[index] = rng.choice(alternatives)
        plan = hold_orphans(plan, possible)
        if tuple(plan) not in seen:
            seen.add(tuple(plan))
            plans.append(plan)
    return plans


def play_phase(game):
    for power in game.powers:
        state = game.powers[power]
        if state.units or state.centers:
            game.set_orders(power, choose_orders(game, power))
    game.process()


def rollout(game, power, plan, opponents, seed, depth):
    """Play ``plan`` now, then DumbBot for everyone, and score the result for ``power``."""
    future = clone(game)
    for other, orders in opponents.items():
        future.set_orders(other, orders)
    future.set_orders(power, plan)
    future.process()
    movements = 1
    random.seed(seed)
    while not future.is_game_done and (future.phase_type != 'M' or movements < depth):
        movements += future.phase_type == 'M'
        play_phase(future)
    return value(future, power)


def search_orders(game, power, candidates=4, rollouts=2, depth=2, rng=None, tactics=False):
    """Pick orders for ``power``; non-movement phases and one-plan cases use DumbBot."""
    saved = random.getstate()  # Searching must not change the dice the real game sees.
    try:
        base = choose_orders(game, power)
        if game.phase_type != 'M' or not base:
            return base
        rng = rng or random.Random(random.getrandbits(32))
        plans = candidate_plans(game, power, base, candidates, rng, tactics)
        if len(plans) == 1:
            return base
        totals = [0.0] * len(plans)
        for _ in range(rollouts):
            seed = rng.getrandbits(32)
            random.seed(seed)
            opponents = {other: choose_orders(game, other) for other in game.powers
                         if other != power and (game.powers[other].units or game.powers[other].centers)}
            for index, plan in enumerate(plans):
                totals[index] += rollout(game, power, plan, opponents, seed + 1, depth)
        best = max(range(len(plans)), key=lambda index: (totals[index], -index))
        return plans[best]
    finally:
        random.setstate(saved)


# Allowed settings and their upper limits; a move costs roughly candidates * rollouts * depth.
LIMITS = {'candidates': 20, 'rollouts': 10, 'depth': 4}


def valid_settings(settings):
    return (isinstance(settings, dict)
            and all(type(value) is bool if name == 'tactics' else
                    name in LIMITS and type(value) is int and 1 <= value <= LIMITS[name]
                    for name, value in settings.items()))


def make_player(candidates=4, rollouts=2, depth=2, tactics=False):
    return lambda game, power: search_orders(game, power, candidates, rollouts, depth, tactics=tactics)
