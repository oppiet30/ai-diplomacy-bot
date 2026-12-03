"""Model choices must pass independent legality and completeness checks."""
from cpu_bot.strategy import choose_orders
from .ollama import ModelError
from .coordination import coordination_issues, repair_coordination, validate_coordination
from .feedback import own_supports


def legal_choices(game, power):
    possible = game.get_all_possible_orders()
    choices = {}
    for unit in game.get_units(power):
        location = unit.split()[1]
        rows = possible.get(location, possible.get(location[:3], []))
        choices[unit] = sorted(set(order for order in rows if order.startswith(unit + ' ')))
    return choices


def empty_center_threats(game, power):
    """Own supply centers with no own unit on them that an enemy unit can enter.

    Uses the engine's legal moves, so army/fleet adjacency and coasts are exact.
    """
    possible = game.get_all_possible_orders()
    occupied = {unit.split()[1][:3] for unit in game.get_units(power)}
    threats = []
    for center in sorted(game.get_centers(power)):
        if center[:3] in occupied:
            continue
        enemies = []
        for other in game.powers:
            if other == power:
                continue
            for unit in game.get_units(other):
                if unit.startswith('*'):
                    continue
                prefix = unit + ' - '
                rows = possible.get(unit.split()[1], [])
                if any(row.startswith(prefix) and row[len(prefix):].split()[0][:3] == center[:3]
                       for row in rows):
                    enemies.append(unit)
        if enemies:
            threats.append({'center': center, 'enemy_units_that_can_enter': enemies})
    return threats


def limit_retries(choices, failed):
    """Apply the rule for a move that has failed twice or more in a row.

    It may be tried again only with more own support than last time. Where that is
    impossible the move is removed now. Returns the orders still on offer, the
    removed moves, and ``{move: supports last time}`` for those needing support.
    """
    offered = {unit: list(orders) for unit, orders in choices.items()}
    removed, needing = [], {}
    for move in failed:
        order, last = move['order'], move['own_supports_last_time']
        if move['turns_in_a_row'] < 2:
            continue
        available = sum(any(own_supports([o], order) for o in orders) for orders in choices.values())
        if available > last:
            needing[order] = last
        else:
            removed.append(order)
            remove_move(offered, order)
    return offered, removed, needing


def remove_move(offered, move):
    """Drop ``move``, and own supports and convoys for it, from the orders on offer."""
    unit_type, location, _, destination = move.split()[:4]
    for unit, orders in offered.items():
        offered[unit] = [o for o in orders if o != move and not (
            len(o.split()) == 7 and o.split()[3:6] == [unit_type, location, '-']
            and o.split()[6][:3] == destination[:3])]


def short_of_support(orders, needing):
    return [move for move, last in needing.items()
            if move in orders and own_supports(orders, move) <= last]


def hold_instead(orders, moves, offered):
    """Replace ``moves`` with holds and fix supports that this leaves without a target."""
    held = [' '.join(o.split()[:2]) + ' H' if o in moves else o for o in orders]
    return [o if o in offered.get(' '.join(o.split()[:2]), ()) else ' '.join(o.split()[:2]) + ' H'
            for o in repair_coordination(held, offered)]


def validate_orders(orders, choices):
    if not isinstance(orders, list) or len(orders) != len(choices):
        count = len(orders) if isinstance(orders, list) else type(orders).__name__
        raise ModelError(f'Model returned {count} orders for {len(choices)} units')
    used = set()
    for order in orders:
        if not isinstance(order, str) or len(order) > 160:
            raise ModelError(f'Invalid order value {str(order)[:60]!r}')
        units = [unit for unit, legal in choices.items() if order in legal]
        if len(units) != 1 or units[0] in used:
            reason = 'duplicate unit' if len(units) == 1 else 'not legal for any own unit'
            raise ModelError(f'Illegal order {order[:60]!r} ({reason})')
        used.add(units[0])
    return orders


class Player:
    def __init__(self, model, fallback=True, log=print, feedback=None):
        self.model, self.fallback, self.log = model, fallback, log
        self.feedback, self.feedback_key = feedback, None

    def begin_turn(self, server, game_id, game, power):
        self.feedback_key = self.feedback.key(server, game_id, power) if self.feedback else None

    def submitted(self, game, power, orders):
        if self.feedback and self.feedback_key and game.phase_type == 'M':
            try:
                self.feedback.save(self.feedback_key, game, power, orders)
            except OSError:
                self.log(f'{power}: orders submitted, but previous-turn feedback could not be saved')

    @staticmethod
    def adjacency(game, choices):
        # Only the map around our own units; the full map overflows small contexts.
        near = {unit.split()[1] for unit in choices}
        for location in list(near):
            near.update(game.map.loc_abut.get(location, []))
        return {location: sorted(game.map.loc_abut[location])
                for location in sorted(near) if location in game.map.loc_abut}

    def ask(self, position, power, offered):
        result = validate_orders(self.model.orders(position), offered)
        if coordination_issues(result):
            repaired = repair_coordination(result, offered)
            if not coordination_issues(repaired):
                self.log(f'{power}: repaired conflicting own-unit orders {result} -> {repaired}')
                result = validate_orders(repaired, offered)
        return validate_coordination(result)

    def __call__(self, game, power):
        # Use the tested phase adapter for retreats/builds in this first version.
        if game.phase_type != 'M':
            self.log(f'{power}: DumbBot handles retreat/build phase')
            return choose_orders(game, power)
        choices = legal_choices(game, power)
        if not choices:
            return []
        baseline = validate_orders(choose_orders(game, power), choices)
        previous = (self.feedback.previous(self.feedback_key, game, power)
                    if self.feedback and self.feedback_key else None)
        offered, removed, needing = limit_retries(choices, previous['failed_moves'] if previous else [])
        # DumbBot has no memory, so its suggestion (also the fallback) follows the same rule.
        repeats = [o for o in baseline if o in removed] + short_of_support(baseline, needing)
        if repeats:
            baseline = validate_orders(hold_instead(baseline, repeats, offered), offered)
        if removed:
            self.log(f'{power}: not offering moves that keep failing: {removed}')
        if previous:
            previous['removed_failed_moves'] = removed
            previous['failed_moves_needing_more_support'] = list(needing)
        position = {
            'power': power, 'phase': game.get_current_phase(),
            'powers': {name: {'units': game.get_units(name),
                              'centers': list(state.centers)}
                       for name, state in game.powers.items()},
            'supply_centers': sorted(game.map.scs),
            'adjacency': self.adjacency(game, choices),
            'baseline_orders': baseline,
            'baseline_coordination_issues': coordination_issues(baseline),
            'empty_center_threats': empty_center_threats(game, power),
            'previous_turn': previous,
            'legal_orders': offered}
        try:
            result = self.ask(position, power, offered)
            repeats = short_of_support(result, needing)
            if repeats:
                # Ask once more without them; the model must then choose something else.
                self.log(f'{power}: asking again without unsupported retries {repeats}')
                for move in repeats:
                    del needing[move]
                    remove_move(offered, move)
                previous['removed_failed_moves'] = removed + repeats
                previous['failed_moves_needing_more_support'] = list(needing)
                position['baseline_orders'] = baseline = hold_instead(
                    baseline, [o for o in baseline if o in repeats], offered)
                position['baseline_coordination_issues'] = coordination_issues(baseline)
                result = self.ask(position, power, offered)
                repeats = short_of_support(result, needing)
                if repeats:
                    self.log(f'{power}: holding instead of unsupported retries {repeats}')
                    result = validate_coordination(hold_instead(result, repeats, offered))
            self.log(f'{power} {position["phase"]}: validated Ollama orders')
            if all(order.endswith(' H') for order in result):
                self.log(f'{power}: all units holding; review strategic progress')
            return result
        except ModelError as error:
            if not self.fallback:
                self.log(f'{power} {position["phase"]}: model rejected ({error}); fallback disabled; no orders submitted')
                raise ModelError('Model failed validation; no orders submitted') from None
            self.log(f'{power} {position["phase"]}: model rejected ({error}); using validated DumbBot fallback')
            return baseline
