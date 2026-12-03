"""A faster ``calculate_factors`` for DumbBot, with identical results.

DumbBot spends most of its time rediscovering, in every proximity pass, which
unit positions neighbor each other. That depends only on the map, so it is
worked out once per map and reused. The original ruleset file is not edited:
``accelerate`` replaces the function on a loaded copy of the module.
"""


def _structure(game_map):
    """All unit positions, and for each its same-province and neighboring positions, in order."""
    all_units = [f'{unit_type} {loc.upper()}'
                 for unit_type in 'AF'
                 for loc in game_map.locs
                 if game_map.is_valid_unit(f'{unit_type} {loc.upper()}')]
    links = []
    for unit in all_units:
        adj_locs = set()
        for dest_coast in game_map.find_coasts(unit[2:5]):
            adj_locs |= {loc.upper()[:3] for loc in game_map.abut_list(dest_coast, incl_no_coast=True)}
        same = [other for other in all_units if other[2:5] == unit[2:5]]
        near = [other for other in all_units
                if other[2:5] in adj_locs
                and (game_map.abuts(other[0], other[2:], '-', unit[2:])
                     or game_map.abuts(other[0], other[2:], '-', unit[2:5]))]
        links.append((unit, same, near))
    return all_units, links


def accelerate(rules):
    """Replace ``rules.calculate_factors`` on this module instance and return it."""
    cache = {}

    def calculate_factors(game, power_name, proximity_attack_weight, proximity_defense_weight):
        if game.map.name not in cache:
            cache[game.map.name] = _structure(game.map)
        all_units, links = cache[game.map.name]
        attack_map, defense_map = rules.calculate_attack_defense(game, power_name)
        proximity_maps = [{unit: (attack_map[unit[2:5]] * proximity_attack_weight
                                  + defense_map[unit[2:5]] * proximity_defense_weight)
                           for unit in all_units}]
        for depth in range(1, rules.PROXIMITY_DEPTHS):
            previous = proximity_maps[depth - 1]
            current = {}
            for unit, same, near in links:
                self_contrib = 0
                for other in same:
                    self_contrib = max(self_contrib, previous[other])
                other_contrib = 0.
                for other in near:
                    other_contrib += previous[other]
                current[unit] = (self_contrib + other_contrib) / 5.
            proximity_maps.append(current)
        counts = rules.calculate_adjacent_unit_counts(game)
        provinces = [loc.upper() for loc in game.map.locs if '/' not in loc]
        strength_map = {loc: 0 for loc in provinces}
        competition_map = {loc: 0 for loc in provinces}
        for loc in provinces:
            for adjacent_power, count in counts[loc].items():
                if adjacent_power == power_name:
                    strength_map[loc] = count
                else:
                    competition_map[loc] = max(competition_map[loc], count)
        return rules.Factors(proximity_maps=proximity_maps, competition_map=competition_map,
                             strength_map=strength_map, defense_map=defense_map)

    rules.calculate_factors = calculate_factors
    return rules
