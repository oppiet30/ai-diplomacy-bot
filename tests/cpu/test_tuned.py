import unittest

from diplomacy import Game

from cpu_bot import strategy
from cpu_bot.tuned import load_rules


class TunedRulesTests(unittest.TestCase):
    def test_multipliers_apply_to_one_copy_only(self):
        before = list(strategy._rules.SPRING_PROXIMITY_WEIGHTS)
        tuned = load_rules({'SPRING_PROXIMITY_WEIGHTS': 2, 'FALL_STRENGTH_WEIGHT': 0.5})
        other = load_rules()
        self.assertEqual(tuned.SPRING_PROXIMITY_WEIGHTS, [item * 2 for item in before])
        self.assertEqual(tuned.FALL_STRENGTH_WEIGHT, 500)
        self.assertEqual(other.SPRING_PROXIMITY_WEIGHTS, before)
        self.assertEqual(strategy._rules.SPRING_PROXIMITY_WEIGHTS, before)
        self.assertEqual(strategy._rules.FALL_STRENGTH_WEIGHT, 1000)

    def test_probability_is_clamped_and_unknown_names_rejected(self):
        self.assertEqual(load_rules({'PLAY_ALTERNATIVE': 10}).PLAY_ALTERNATIVE, 1.0)
        with self.assertRaises(ValueError):
            load_rules({'SIZE_CONSTANT': 2})

    def test_tuned_copy_still_returns_legal_orders(self):
        game = Game()
        rules = load_rules({'SPRING_PROXIMITY_ATTACK_WEIGHT': 3})
        legal = {order for rows in game.get_all_possible_orders().values() for order in rows}
        for power in game.powers:
            self.assertTrue(set(strategy.choose_orders(game, power, rules=rules)) <= legal)


if __name__ == '__main__':
    unittest.main()
