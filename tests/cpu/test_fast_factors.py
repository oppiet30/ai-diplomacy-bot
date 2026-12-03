import importlib.util
import random
import unittest

from diplomacy import Game

from cpu_bot import strategy


def original_rules():
    spec = importlib.util.spec_from_file_location('original_dumbbot', strategy._path)
    rules = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rules)
    return rules


class FastFactorsTests(unittest.TestCase):
    def test_same_factors_and_orders_as_the_original(self):
        slow, fast = original_rules(), strategy._rules
        self.assertIsNot(slow.calculate_factors.__code__, fast.calculate_factors.__code__)
        random.seed(11)
        game, phases = Game(), set()
        for step in range(30):
            if game.is_game_done:
                break
            phases.add(game.phase_type)
            for power in game.powers:
                a = slow.calculate_factors(game, power, 700, 300)
                b = fast.calculate_factors(game, power, 700, 300)
                self.assertEqual(a.proximity_maps, b.proximity_maps)
                self.assertEqual(a.strength_map, b.strength_map)
                self.assertEqual(a.competition_map, b.competition_map)
                self.assertEqual(a.defense_map, b.defense_map)
                random.seed(step)
                expected = slow.run_game(game, power)
                random.seed(step)
                self.assertEqual(fast.run_game(game, power), expected)
            for power in game.powers:
                game.set_orders(power, strategy.choose_orders(game, power))
            game.process()
        self.assertEqual(phases, {'M', 'R', 'A'})


if __name__ == '__main__':
    unittest.main()
