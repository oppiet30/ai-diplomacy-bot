import unittest

from diplomacy import Game

from tools.tournament import POWERS, load_player, play_game, random_legal, summarize


class TournamentTests(unittest.TestCase):
    def test_random_player_only_plays_legal_orders(self):
        for seed in range(3):
            game = Game()
            for _ in range(6):
                legal = {order for rows in game.get_all_possible_orders().values() for order in rows}
                for power in POWERS:
                    orders = random_legal(game, power)
                    game.set_orders(power, orders)
                    self.assertTrue(set(orders) <= legal | {'WAIVE'}, orders)
                game.process()

    def test_search_player_names_resolve(self):
        self.assertTrue(callable(load_player('search')))
        self.assertTrue(callable(load_player('search:3:1:1')))
        self.assertEqual(play_game('search:2:1:1', {'FRANCE'}, 1, 4).keys(), set(POWERS))

    def test_summarize_splits_challenger_from_field(self):
        centers = dict.fromkeys(POWERS, 3)
        centers['FRANCE'] = 18
        stats = summarize([({'FRANCE'}, centers), ({'ITALY'}, dict.fromkeys(POWERS, 0))])
        self.assertEqual(stats['challenger_wins'], 1)
        self.assertEqual(stats['challenger_eliminated'], 1)
        self.assertEqual(stats['challenger_avg'], 9.0)

    def test_game_is_reproducible_for_a_seed(self):
        first = play_game('random', {'FRANCE'}, 2, 5)
        self.assertEqual(first, play_game('random', {'FRANCE'}, 2, 5))
