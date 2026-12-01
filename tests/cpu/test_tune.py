import random
import unittest

from cpu_bot.tuned import TUNABLE
from tools.tune import HIGH, LOW, mutate


class MutateTests(unittest.TestCase):
    def test_changes_only_requested_count_and_stays_in_bounds(self):
        rng = random.Random(3)
        weights = dict.fromkeys(TUNABLE, 1.0)
        for _ in range(200):
            child = mutate(weights, rng, 3, 2.0)
            self.assertLessEqual(sum(child[name] != 1.0 for name in TUNABLE), 3)
            self.assertTrue(all(LOW <= value <= HIGH for value in child.values()))
        self.assertEqual(weights, dict.fromkeys(TUNABLE, 1.0))


if __name__ == '__main__':
    unittest.main()
