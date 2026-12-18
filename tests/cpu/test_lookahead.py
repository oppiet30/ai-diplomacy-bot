import random
import unittest

from diplomacy import Game

from cpu_bot.lookahead import candidate_plans, clone, hold_orphans, search_orders
from cpu_bot.strategy import choose_orders


def game_after_springs():
    game = Game()
    for _ in range(3):
        for power in game.powers:
            game.set_orders(power, choose_orders(game, power))
        game.process()
    return game


class LookaheadTests(unittest.TestCase):
    def test_clone_matches_and_is_independent(self):
        game = game_after_springs()
        copy = clone(game)
        self.assertEqual(copy.get_all_possible_orders(), game.get_all_possible_orders())
        before = game.get_state()['units']
        for power in copy.powers:
            copy.set_orders(power, choose_orders(copy, power))
        copy.process()
        self.assertEqual(game.get_state()['units'], before)

    def test_candidates_are_legal_distinct_and_one_order_per_unit(self):
        game = Game()
        base = choose_orders(game, 'FRANCE')
        plans = candidate_plans(game, 'FRANCE', base, 5, random.Random(1))
        legal = {order for rows in game.get_all_possible_orders().values() for order in rows}
        self.assertEqual(plans[0], base)
        self.assertEqual(len({tuple(plan) for plan in plans}), len(plans))
        for plan in plans:
            self.assertTrue(set(plan) <= legal)
            self.assertEqual(sorted(order[:5] for order in plan), sorted(order[:5] for order in base))

    def test_orphan_support_becomes_hold(self):
        game = Game()
        possible = game.get_all_possible_orders()
        plan = ['F LON S F EDI', 'F EDI - NTH', 'A LVP - YOR']
        self.assertEqual(hold_orphans(plan, possible), ['F LON H', 'F EDI - NTH', 'A LVP - YOR'])
        plan = ['F LON S F EDI - NTH', 'F EDI - NTH', 'A LVP - YOR']
        self.assertEqual(hold_orphans(plan, possible), plan)
        plan = ['F LON S F EDI - NTH', 'F EDI - NWG', 'A LVP - YOR']
        self.assertEqual(hold_orphans(plan, possible), ['F LON H', 'F EDI - NWG', 'A LVP - YOR'])

    def test_search_returns_legal_orders_and_leaves_state_alone(self):
        game = game_after_springs()
        units, phase = game.get_state()['units'], game.get_current_phase()
        random.seed(7)
        stream = random.getstate()
        orders = search_orders(game, 'FRANCE', candidates=3, rollouts=1, depth=1, rng=random.Random(2))
        legal = {order for rows in game.get_all_possible_orders().values() for order in rows}
        self.assertTrue(set(orders) <= legal)
        self.assertEqual(len(orders), len(game.get_units('FRANCE')))
        self.assertEqual(game.get_state()['units'], units)
        self.assertEqual(game.get_current_phase(), phase)
        self.assertEqual(random.getstate(), stream)

    def test_non_movement_phases_use_dumbbot(self):
        game = Game()
        while game.phase_type != 'A':
            for power in game.powers:
                game.set_orders(power, choose_orders(game, power))
            game.process()
        random.seed(3)
        expected = choose_orders(game, 'FRANCE')
        random.seed(3)
        self.assertEqual(search_orders(game, 'FRANCE'), expected)


if __name__ == '__main__':
    unittest.main()
