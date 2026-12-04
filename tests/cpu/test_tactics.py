import random
import unittest

from diplomacy import Game

from cpu_bot.lookahead import candidate_plans
from cpu_bot.strategy import choose_orders
from cpu_bot.tactics import apply, convoy_plans, reach, tactical_plans
from tools.tournament import load_player


def position(units, centers, name='F1903M'):
    game = Game()
    full = {power: [] for power in game.powers}
    owned = {power: [] for power in game.powers}
    full.update(units)
    owned.update(centers)
    game.set_state({'name': name, 'units': full, 'centers': owned})
    return game


class TacticsTests(unittest.TestCase):
    def test_builds_a_supported_attack_on_a_defended_center(self):
        game = position({'FRANCE': ['A BUR', 'A RUH'], 'GERMANY': ['A MUN']},
                        {'FRANCE': ['PAR'], 'GERMANY': ['MUN']})
        base = ['A BUR H', 'A RUH H']
        plans = tactical_plans(game, 'FRANCE', base, 6)
        supported = [['A BUR - MUN', 'A RUH S A BUR - MUN'], ['A BUR S A RUH - MUN', 'A RUH - MUN']]
        self.assertTrue(any(plan in supported for plan in plans), plans)

    def test_defends_a_threatened_center(self):
        game = position({'FRANCE': ['A PAR', 'A GAS'], 'GERMANY': ['A BUR']},
                        {'FRANCE': ['PAR', 'MAR'], 'GERMANY': ['MUN']})
        plans = tactical_plans(game, 'FRANCE', ['A PAR - PIC', 'A GAS - SPA'], 8)
        self.assertTrue(any('A GAS - MAR' in plan for plan in plans), plans)

    def test_convoys_an_army_to_a_center_it_cannot_walk_to(self):
        game = position({'ENGLAND': ['A LON', 'F NTH']}, {'ENGLAND': ['LON', 'EDI']})
        plans = tactical_plans(game, 'ENGLAND', ['A LON H', 'F NTH H'], 6)
        carried = [plan for plan in plans if plan[0].endswith(' VIA')]
        self.assertTrue(carried, plans)
        for army, fleet in carried:
            self.assertEqual(fleet, 'F NTH C A LON - ' + army.split()[3])
        game.set_orders('ENGLAND', carried[0])
        game.process()
        self.assertIn('A ' + carried[0][0].split()[3], game.get_units('ENGLAND'))

    def test_supports_a_convoy_onto_a_defended_center(self):
        game = position({'ENGLAND': ['A LON', 'F NTH', 'F SKA'], 'GERMANY': ['A DEN']},
                        {'ENGLAND': ['LON', 'EDI', 'HOL', 'BEL', 'NWY'], 'GERMANY': ['DEN']})
        base = ['A LON H', 'F NTH H', 'F SKA H']
        possible = game.get_all_possible_orders()
        plans = [plan for _, plan in convoy_plans(game, 'ENGLAND', base, possible,
                                                  reach(game, 'ENGLAND', possible))]
        self.assertIn(['A LON - DEN VIA', 'F NTH C A LON - DEN', 'F SKA S A LON - DEN'], plans)

    def test_no_convoy_where_the_army_can_walk_or_has_no_own_fleet(self):
        for units in ({'ENGLAND': ['A YOR', 'F IRI']},
                      {'ENGLAND': ['A LON'], 'FRANCE': ['F NTH']}):
            game = position(units, {'ENGLAND': ['LON']})
            base = [unit + ' H' for unit in game.get_units('ENGLAND')]
            possible = game.get_all_possible_orders()
            self.assertEqual(convoy_plans(game, 'ENGLAND', base, possible, {}), [])

    def test_changed_units_do_not_leave_clashing_orders(self):
        base = ['A BUR - BEL', 'A RUH S A BUR - BEL', 'A PIC - MUN']
        result = apply(base, {'A BUR': 'A BUR - MUN'}, 'MUN')
        self.assertEqual(result, ['A BUR - MUN', 'A RUH H', 'A PIC H'])

    def test_plans_are_legal_with_one_order_per_unit(self):
        random.seed(5)
        game = Game()
        for _ in range(14):
            if game.phase_type == 'M':
                legal = {order for rows in game.get_all_possible_orders().values() for order in rows}
                for power in game.powers:
                    base = choose_orders(game, power)
                    if not base:
                        continue
                    for plan in candidate_plans(game, power, base, 6, random.Random(1), tactics=True):
                        self.assertTrue(set(plan) <= legal, plan)
                        self.assertEqual([o.split()[:2] for o in plan], [o.split()[:2] for o in base])
            for power in game.powers:
                game.set_orders(power, choose_orders(game, power))
            game.process()

    def test_tournament_names(self):
        self.assertTrue(callable(load_player('tactical')))
        self.assertTrue(callable(load_player('tactical:6:2:2')))


if __name__ == '__main__':
    unittest.main()
