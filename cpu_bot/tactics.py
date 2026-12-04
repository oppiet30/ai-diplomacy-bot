"""Deliberate attack and defense plans to offer the lookahead search.

Random single-order changes rarely produce a supported attack, because two units
have to change together. These plans are built on purpose: attack a province
with as much support as its defense calls for, cover a threatened supply center,
or carry an army by sea to a center it cannot reach on foot. Units not involved
keep their base order unless it would now clash.
The plans are only ideas; the search's rollouts decide whether any is better.
"""

# Each convoy plan offered takes a candidate away from attacks and defenses.
CONVOY_PLANS = 2


def province(location):
    return location[:3]


def reach(game, power, possible):
    """Map each province to the other powers' units that can move there directly."""
    result = {}
    for other in game.powers:
        if other == power:
            continue
        for unit in game.get_units(other):
            if unit.startswith('*'):
                continue
            for order in possible.get(unit.split()[1], []):
                if order.startswith(unit + ' - ') and not order.endswith(' VIA'):
                    result.setdefault(province(order.split()[3]), {})[unit] = other
    return result


def direct_move(unit, target, possible):
    for order in possible.get(unit.split()[1], []):
        words = order.split()
        if order.startswith(unit + ' - ') and not order.endswith(' VIA') and province(words[3]) == target:
            return order
    return None


def support(helper, unit, target, possible):
    """``helper`` supporting ``unit`` into ``target``, or supporting its hold if target is None."""
    for order in possible.get(helper.split()[1], []):
        words = order.split()
        if not order.startswith(f'{helper} S {unit}'):
            continue
        if target is None and len(words) == 5:
            return order
        if target is not None and len(words) == 7 and province(words[6]) == target:
            return order
    return None


def apply(base, changes, target=None):
    """Return ``base`` with ``changes`` (unit -> order), holding units whose order now clashes."""
    orders = {' '.join(order.split()[:2]): order for order in base}
    orders.update(changes)
    fixed = set(changes)
    while True:
        staying = {province(unit.split()[1]) for unit in fixed if orders[unit].split()[2] != '-'}
        clash = None
        for unit, order in orders.items():
            if unit in changes or unit in fixed:
                continue
            words = order.split()
            if words[2] == '-' and (province(words[3]) == target or province(words[3]) in staying):
                clash = unit
            elif words[2] in ('S', 'C') and f'{words[3]} {words[4]}' in fixed:
                clash = unit
            if clash:
                break
        if not clash:
            return [orders[' '.join(order.split()[:2])] for order in base]
        orders[clash] = f'{clash} H'
        fixed.add(clash)


def attack_plans(game, power, base, possible, threats):
    """(score, plan) for attacks on provinces without an own unit."""
    units = [unit for unit in game.get_units(power) if not unit.startswith('*')]
    own = {province(unit.split()[1]) for unit in units}
    occupants = {province(unit.split()[1]): (unit, other) for other in game.powers if other != power
                 for unit in game.get_units(other) if not unit.startswith('*')}
    supply = {province(center) for center in game.map.scs}
    mine = {province(center) for center in game.get_centers(power)}
    fall = game.get_current_phase().startswith('F')
    plans = []
    for target in sorted((supply - mine - own) | (set(occupants) - own)):
        occupant = occupants.get(target)
        rivals = threats.get(target, {})
        # Supports wanted: enough to beat the occupant and the units that could back it up.
        if occupant:
            wanted = 1 + sum(owner == occupant[1] for owner in rivals.values())
        else:
            wanted = 1 if rivals else 0
        best = None
        for mover in units:
            move = direct_move(mover, target, possible)
            if not move:
                continue
            helpers = [(len(threats.get(province(helper.split()[1]), {})), helper, order)
                       for helper in units if helper != mover
                       for order in [support(helper, mover, target, possible)] if order]
            # Prefer helpers that few enemies can reach, so their support is harder to cut.
            chosen = sorted(helpers)[:wanted]
            if occupant and not chosen:
                continue
            option = (len(chosen), -sum(row[0] for row in chosen), mover, move, chosen)
            if best is None or option[:3] > best[:3]:
                best = option
        if best is None:
            continue
        count, safety, mover, move, chosen = best
        changes = {mover: move, **{helper: order for _, helper, order in chosen}}
        score = (3 if target in supply else 1) * (2 if fall else 1)
        score += 1.5 if count >= wanted else -1.0
        score += 0.1 * safety - 0.2 * count
        plans.append((score, apply(base, changes, target)))
    return plans


def defense_plans(game, power, base, possible, threats):
    """(score, plan) that cover own supply centers an enemy can enter."""
    units = [unit for unit in game.get_units(power) if not unit.startswith('*')]
    standing = {province(unit.split()[1]): unit for unit in units}
    fall = game.get_current_phase().startswith('F')
    plans = []
    for center in sorted({province(center) for center in game.get_centers(power)}):
        enemies = threats.get(center)
        if not enemies:
            continue
        score = 3 * (2 if fall else 1) + 0.2 * len(enemies)
        holder = standing.get(center)
        if holder:
            helpers = [order for unit in units if unit != holder
                       for order in [support(unit, holder, None, possible)] if order]
            changes = {holder: f'{holder} H'}
            for order in helpers[:len(enemies) - 1 or 1]:
                changes[' '.join(order.split()[:2])] = order
            plans.append((score, apply(base, changes, center)))
            continue
        for mover in units:
            move = direct_move(mover, center, possible)
            if not move:
                continue
            changes = {mover: move}
            for unit in units:
                order = unit != mover and support(unit, mover, center, possible)
                if order:
                    changes[unit] = order
                    break
            plans.append((score, apply(base, changes, center)))
    return plans


def convoy_plans(game, power, base, possible, threats):
    """(score, plan) that convoy an army with one own fleet to a supply center.

    Only centers the army cannot move to directly are considered. Longer chains of
    fleets, and fleets belonging to other powers, are left alone.
    """
    units = [unit for unit in game.get_units(power) if not unit.startswith('*')]
    own = {province(unit.split()[1]) for unit in units}
    occupants = {province(unit.split()[1]): other for other in game.powers if other != power
                 for unit in game.get_units(other) if not unit.startswith('*')}
    supply = {province(center) for center in game.map.scs}
    mine = {province(center) for center in game.get_centers(power)}
    fall = game.get_current_phase().startswith('F')
    best = {}
    for army in units:
        for move in possible.get(army.split()[1], []):
            words = move.split()
            if not move.startswith(army + ' - ') or words[-1] != 'VIA':
                continue
            target = province(words[3])
            if target not in supply - mine - own or direct_move(army, target, possible):
                continue
            rivals = threats.get(target, {})
            occupant = occupants.get(target)
            if occupant:
                wanted = 1 + sum(owner == occupant for owner in rivals.values())
            else:
                wanted = 1 if rivals else 0
            for fleet in units:
                carry = f'{fleet} C {army} - {words[3]}'
                # A fleet that can sail to both ends is enough to carry the army alone.
                if (carry not in possible.get(fleet.split()[1], [])
                        or not direct_move(fleet, province(army.split()[1]), possible)
                        or not direct_move(fleet, target, possible)):
                    continue
                helpers = [(len(threats.get(province(helper.split()[1]), {})), helper, order)
                           for helper in units if helper not in (army, fleet)
                           for order in [support(helper, army, target, possible)] if order]
                chosen = sorted(helpers)[:wanted]
                if occupant and not chosen:
                    continue
                score = 2 if fall else 1
                score *= 3
                score += 1.5 if len(chosen) >= wanted else -1.0
                # Enemies able to reach the fleet can break up the convoy.
                score -= 0.5 * len(threats.get(province(fleet.split()[1]), {}))
                score -= 0.1 * sum(row[0] for row in chosen) + 0.2 * len(chosen)
                if target not in best or score > best[target][0]:
                    changes = {army: move, fleet: carry,
                               **{helper: order for _, helper, order in chosen}}
                    best[target] = (score, apply(base, changes, target))
    return sorted(best.values(), key=lambda row: -row[0])[:CONVOY_PLANS]


def tactical_plans(game, power, base, limit):
    """Up to ``limit`` distinct plans, taking the best attacks, defenses and convoys in turn."""
    possible = game.get_all_possible_orders()
    threats = reach(game, power, possible)
    ranked = [sorted(maker(game, power, base, possible, threats), key=lambda row: -row[0])
              for maker in (attack_plans, defense_plans, convoy_plans)]
    plans, seen = [], {tuple(base)}
    while len(plans) < limit and any(ranked):
        for queue in ranked:
            while queue:
                plan = queue.pop(0)[1]
                if tuple(plan) not in seen:
                    seen.add(tuple(plan))
                    plans.append(plan)
                    break
            if len(plans) >= limit:
                break
    return plans
