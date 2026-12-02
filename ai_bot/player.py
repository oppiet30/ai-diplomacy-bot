"""Model choices must pass independent legality and completeness checks."""
from cpu_bot.strategy import choose_orders
from .ollama import ModelError
from .coordination import coordination_issues, repair_coordination, validate_coordination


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

    def __call__(self, game, power):
        # Use the tested phase adapter for retreats/builds in this first version.
        if game.phase_type != 'M':
            self.log(f'{power}: DumbBot handles retreat/build phase')
            return choose_orders(game, power)
        choices = legal_choices(game, power)
        if not choices:
            return []
        baseline = validate_orders(choose_orders(game, power), choices)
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
            'previous_turn': (self.feedback.previous(self.feedback_key, game, power)
                              if self.feedback and self.feedback_key else None),
            'legal_orders': choices}
        try:
            result = validate_orders(self.model.orders(position), choices)
            if coordination_issues(result):
                repaired = repair_coordination(result, choices)
                if not coordination_issues(repaired):
                    self.log(f'{power}: repaired conflicting own-unit orders {result} -> {repaired}')
                    result = validate_orders(repaired, choices)
            result = validate_coordination(result)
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
