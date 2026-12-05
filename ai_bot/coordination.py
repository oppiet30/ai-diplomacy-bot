"""Planning checks for our own orders, independent of adjudication rules."""
from .ollama import ModelError


def coordination_issues(orders):
    own = {' '.join(o.split()[:2]): o.split() for o in orders}
    by_province = {unit.split()[1][:3]: words for unit, words in own.items()}
    issues, destinations = [], {}
    for unit, words in own.items():
        action = words[2]
        if action == '-':
            destination = words[3][:3]
            if destination in destinations:
                issues.append(f'{unit}: competing own moves to {destination}')
            destinations[destination] = unit
            occupant = by_province.get(destination)
            if occupant and occupant[2] != '-':
                issues.append(f'{unit}: moving into an own unit that is not moving')
            # A direct head-to-head swap cannot work; convoy swaps can.
            if (occupant and occupant[2] == '-' and occupant[3][:3] == words[1][:3]
                    and 'VIA' not in words and 'VIA' not in occupant):
                issues.append(f'{unit}: direct swap with an own unit')
            if 'VIA' in words and not any(
                    other[2] == 'C' and len(other) == 7 and other[3] == words[0]
                    and other[4][:3] == words[1][:3] and other[6][:3] == destination
                    for other in own.values()):
                issues.append(f'{unit}: VIA move has no matching own convoy order')
        elif action in ('S', 'C'):
            target = by_province.get(words[4][:3])
            if action == 'C' and not target:
                issues.append(f'{unit}: convoys a unit that is not ours')
            if action == 'S' and not target and len(words) == 7:
                # A foreign unit is entering a province we hold, or fighting our
                # own unit head to head. Moving into a province we vacate is fine,
                # including by convoy to where the foreign unit started.
                occupant = by_province.get(words[6][:3])
                if occupant and (occupant[2] != '-'
                                 or (occupant[3][:3] == words[4][:3] and 'VIA' not in occupant)):
                    issues.append(f'{unit}: supports a foreign attack on an own unit')
            if target and target[0] == words[3]:
                if len(words) == 5:
                    matches = target[2] != '-'
                else:
                    matches = target[2] == '-' and target[3][:3] == words[6][:3]
                    if action == 'C':
                        matches = matches and 'VIA' in target
                if not matches:
                    issues.append(f'{unit}: {action} does not match the own target order')
    return sorted(set(issues))


def validate_coordination(orders):
    issues = coordination_issues(orders)
    if issues:
        raise ModelError('Model orders contain conflicting own-unit plans: ' + '; '.join(issues)[:300] + ' | model orders: ' + ', '.join(orders)[:400])
    return orders


def repair_coordination(orders, choices):
    """Repair own-unit plans that cannot work, keeping the rest of the plan.

    Both units of a direct swap hold (a swap with one side holding would be a
    move into an own unit that is not moving). A support that disagrees with
    its own target's order is rewritten to match what the target really does
    when that is legal, otherwise the unit holds. When two own units compete
    for one province, or one moves into an own unit that is not moving, the
    unit that causes the clash holds. A support for a foreign attack on an own
    unit becomes a hold. The result is only a candidate; callers must
    re-validate it.
    """
    orders = list(orders)
    for _ in range(2 * len(orders) + 1):
        issues = coordination_issues(orders)
        swapped = {issue.split(':')[0] for issue in issues if 'direct swap' in issue}
        if swapped:
            for index, order in enumerate(orders):
                unit = ' '.join(order.split()[:2])
                if unit in swapped and f'{unit} H' in choices.get(unit, []):
                    orders[index] = f'{unit} H'
            continue
        blocked = {issue.split(':')[0] for issue in issues
                   if 'competing own moves' in issue or 'not moving' in issue
                   or 'foreign attack' in issue}
        if blocked:
            for index, order in enumerate(orders):
                unit = ' '.join(order.split()[:2])
                if unit in blocked and f'{unit} H' in choices.get(unit, []):
                    orders[index] = f'{unit} H'
            continue
        bad = {issue.split(':')[0] for issue in issues
               if 'does not match the own target order' in issue}
        if not bad:
            break
        own = {' '.join(o.split()[:2]): o.split() for o in orders}
        by_province = {unit.split()[1][:3]: words for unit, words in own.items()}
        for index, order in enumerate(orders):
            words = order.split()
            unit = ' '.join(words[:2])
            if unit not in bad:
                continue
            target = by_province[words[4][:3]]
            wanted = None
            if words[2] == 'S':
                wanted = f'{unit} S {target[0]} {target[1]}'
                if target[2] == '-':
                    wanted += f' - {target[3]}'
            hold = f'{unit} H'
            orders[index] = wanted if wanted in choices.get(unit, []) else hold
    return orders
