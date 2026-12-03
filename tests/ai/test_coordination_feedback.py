import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from diplomacy import Game
from ai_bot.coordination import coordination_issues, repair_coordination
from ai_bot.feedback import Feedback
from ai_bot.ollama import ModelError
from ai_bot.player import Player


class CoordinationTests(unittest.TestCase):
    def test_repair_direct_swap(self):
        choices = {'A CON': ['A CON H', 'A CON - ANK'], 'F ANK': ['F ANK H', 'F ANK - CON'],
                   'A ARM': ['A ARM H', 'A ARM - SMY']}
        orders = ['A ARM - SMY', 'F ANK - CON', 'A CON - ANK']
        fixed = repair_coordination(orders, choices)
        self.assertEqual(fixed, ['A ARM - SMY', 'F ANK H', 'A CON H'])
        self.assertFalse(coordination_issues(fixed))
        # Convoy swaps are legitimate and must be left alone.
        convoy = ['F ENG C A LON - BEL', 'A LON - BEL VIA', 'A BEL - LON VIA', 'F NTH C A BEL - LON']
        self.assertEqual(repair_coordination(convoy, {}), convoy)

    def test_repair_competing_and_blocked_moves(self):
        choices = {'A SYR': ['A SYR H', 'A SYR - SMY'], 'F CON': ['F CON H', 'F CON - SMY'],
                   'A SMY': ['A SMY H', 'A SMY - CON'], 'A BUL': ['A BUL H', 'A BUL - RUM']}
        orders = ['A SYR - SMY', 'F CON - SMY', 'A BUL - RUM', 'A SMY - CON']
        fixed = repair_coordination(orders, choices)
        self.assertEqual(fixed, ['A SYR H', 'F CON H', 'A BUL - RUM', 'A SMY H'])
        self.assertFalse(coordination_issues(fixed))
        choices = {'A MOS': ['A MOS H', 'A MOS - STP'], 'F FIN': ['F FIN H', 'F FIN - STP/SC']}
        fixed = repair_coordination(['A MOS - STP', 'F FIN - STP/SC'], choices)
        self.assertEqual(fixed, ['A MOS - STP', 'F FIN H'])

    def test_repair_mismatched_support(self):
        choices = {'A GAL': ['A GAL H', 'A GAL S A BUD - RUM'], 'A GAS': ['A GAS H']}
        fixed = repair_coordination(['A GAL S A BUD', 'A BUD - RUM', 'A VIE - BUD'], choices)
        self.assertEqual(fixed[0], 'A GAL S A BUD - RUM')
        self.assertFalse(coordination_issues(fixed))
        fixed = repair_coordination(['A GAS S A PIC - BRE', 'A PIC - BEL'], choices)
        self.assertEqual(fixed[0], 'A GAS H')

    def test_conflicts(self):
        cases = [
            ['A PAR - BUR', 'A MAR - BUR'],
            ['A PAR - BUR', 'A BUR H'],
            ['A PAR - BUR', 'A BUR - PAR'],
            ['A PAR S A MAR - BUR', 'A MAR - SPA'],
            ['A PAR S A BUR', 'A BUR - MUN'],
            ['F ENG C A LON - BEL', 'A LON H'],
            ['F ENG C A LON - BEL', 'A LON - WAL'],
            ['F ENG C A LON - BEL', 'A LON - BEL'],
            ['A LON - BEL VIA'],  # No own convoy order; the server rejects it.
            ['A GAS - BRE VIA', 'F ENG C A BEL - BRE'],  # Foreign army convoy.
        ]
        for orders in cases:
            with self.subTest(orders=orders):
                self.assertTrue(coordination_issues(orders))

    def test_coherent_sets_and_coasts(self):
        cases = [
            ['A PAR S A MAR - BUR', 'A MAR - BUR'],
            ['A PAR S A BUR', 'A BUR S A MUN'],
            ['A PAR - BUR', 'A BUR - MUN', 'A MUN - TYR'],
            ['F ENG C A LON - BEL', 'A LON - BEL VIA'],
            ['F ENG C A LON - BEL', 'F NTH C A BEL - LON', 'A LON - BEL VIA', 'A BEL - LON VIA'],
            ['F MAO S F WES - SPA', 'F WES - SPA/SC'],
            ['A PAR S A BUR - MUN'],  # Foreign support cannot be matched locally.
        ]
        for orders in cases:
            with self.subTest(orders=orders):
                self.assertFalse(coordination_issues(orders))
        self.assertTrue(coordination_issues(['F MAO - SPA/NC', 'F WES - SPA/SC']))

    def test_competing_moves_are_repaired_not_replaced(self):
        model = Mock()
        model.orders.return_value = ['A PAR - BUR', 'A MAR - BUR', 'F BRE H']
        holds = ['A PAR H', 'A MAR H', 'F BRE H']
        with patch('ai_bot.player.choose_orders', return_value=holds):
            result = Player(model, fallback=False, log=lambda _: None)(Game(), 'FRANCE')
        self.assertEqual(result, ['A PAR - BUR', 'A MAR H', 'F BRE H'])

    def test_legal_but_conflicting_model_falls_back_or_fails_closed(self):
        game = Game()
        holds = ['A PAR H', 'A MAR H', 'F BRE H']
        model = Mock()
        model.orders.return_value = ['A PAR - BUR VIA', 'A MAR H', 'F BRE H']
        with patch('ai_bot.player.choose_orders', return_value=holds):
            self.assertEqual(Player(model, log=lambda _: None)(game, 'FRANCE'), holds)
            with self.assertRaises(ModelError):
                Player(model, fallback=False, log=lambda _: None)(game, 'FRANCE')


class FeedbackTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Feedback(Path(self.directory.name) / 'feedback.private.json')
        self.key = self.store.key('http://test/api.php', 5, 'FRANCE')
        self.game = Game()
        self.orders = ['A PAR - BUR', 'A MAR - SPA', 'F BRE - MAO']

    def test_submission_survives_new_player_and_reports_observations(self):
        model = Mock()
        model.orders.return_value = self.orders
        player = Player(model, feedback=self.store, log=lambda _: None)
        player.begin_turn('http://test/api.php', 5, self.game, 'FRANCE')
        player(self.game, 'FRANCE')
        self.assertFalse(self.store.path.exists())  # Selection/dry-run never saves.
        player.submitted(self.game, 'FRANCE', self.orders)
        self.game.set_units('FRANCE', ['A PAR', 'A SPA', 'F MAO'])
        self.game.set_current_phase('F1901M')
        next_model = Mock()
        next_model.orders.return_value = ['A PAR H', 'A SPA H', 'F MAO H']
        restarted = Player(next_model, feedback=Feedback(self.store.path), log=lambda _: None)
        restarted.begin_turn('http://test/api.php', 5, self.game, 'FRANCE')
        restarted(self.game, 'FRANCE')
        feedback = next_model.orders.call_args.args[0]['previous_turn']
        self.assertEqual(feedback['submitted_orders'], self.orders)
        self.assertEqual([m['own_unit_at_destination'] for m in feedback['move_observations']],
                         [False, True, True])
        self.assertEqual(feedback['centers_gained'], [])

    def test_scoping_same_phase_stale_and_corrupt_records(self):
        self.store.save(self.key, self.game, 'FRANCE', self.orders)
        self.assertIsNone(self.store.previous(self.key, self.game, 'FRANCE'))
        self.game.set_current_phase('F1901M')
        for key in [self.store.key('other', 5, 'FRANCE'),
                    self.store.key('http://test/api.php', 6, 'FRANCE'),
                    self.store.key('http://test/api.php', 5, 'GERMANY')]:
            self.assertIsNone(self.store.previous(key, self.game, 'FRANCE'))
        self.game.set_current_phase('S1902M')
        self.assertIsNone(self.store.previous(self.key, self.game, 'FRANCE'))
        for content in ['broken', '[]', json.dumps({self.key: {'phase': 'F1901M', 'orders': [1]}})]:
            self.store.path.write_text(content)
            self.assertIsNone(self.store.previous(self.key, self.game, 'FRANCE'))

    def test_fall_to_spring_center_changes_and_retreat_build_do_not_overwrite(self):
        self.game.set_current_phase('F1901M')
        self.store.save(self.key, self.game, 'FRANCE', self.orders)
        player = Player(Mock(), feedback=self.store)
        player.begin_turn('http://test/api.php', 5, self.game, 'FRANCE')
        self.game.set_current_phase('W1901A')
        player.submitted(self.game, 'FRANCE', ['A PAR B'])
        self.game.set_current_phase('S1902M')
        self.game.set_centers('FRANCE', ['PAR', 'BRE', 'SPA'], reset=True)
        feedback = self.store.previous(self.key, self.game, 'FRANCE')
        self.assertEqual(feedback['centers_gained'], ['SPA'])
        self.assertEqual(feedback['centers_lost'], ['MAR'])

    def play(self, phase, orders):
        self.game.set_current_phase(phase)
        self.store.save(self.key, self.game, 'FRANCE', orders)

    def test_counts_repeated_failed_moves_over_four_turns(self):
        stuck = ['A PAR - BUR', 'A MAR S A PAR - BUR', 'F BRE H']
        for phase in ['S1901M', 'F1901M', 'S1902M', 'F1902M', 'S1903M']:
            self.play(phase, stuck)
        self.game.set_current_phase('F1903M')
        feedback = self.store.previous(self.key, self.game, 'FRANCE')
        self.assertEqual(feedback['failed_moves'], [
            {'order': 'A PAR - BUR', 'turns_in_a_row': 4, 'own_supports_last_time': 1}])
        self.assertEqual([t['phase'] for t in feedback['earlier_turns']], ['F1902M', 'S1902M', 'F1901M'])
        # A unit that has left its starting province did not fail.
        self.game.set_units('FRANCE', ['A BUR', 'A MAR', 'F BRE'], reset=True)
        self.assertEqual(self.store.previous(self.key, self.game, 'FRANCE')['failed_moves'], [])

    def test_a_gap_or_a_different_order_ends_the_count(self):
        move = ['A PAR - BUR']
        self.play('S1901M', move)
        self.play('S1902M', move)  # F1901M is missing.
        self.game.set_current_phase('F1902M')
        feedback = self.store.previous(self.key, self.game, 'FRANCE')
        self.assertEqual(feedback['failed_moves'][0]['turns_in_a_row'], 1)
        self.assertEqual(feedback['earlier_turns'], [])
        self.play('F1902M', ['A PAR H'])
        self.play('S1903M', move)
        self.game.set_current_phase('F1903M')
        self.assertEqual(self.store.previous(self.key, self.game, 'FRANCE')['failed_moves'][0]['turns_in_a_row'], 1)

    def test_reads_old_records_and_saving_a_phase_twice_keeps_one(self):
        self.store.path.write_text(json.dumps({self.key: {
            'phase': 'S1901M', 'orders': ['A PAR - BUR'], 'centers': ['PAR'], }}))
        self.play('F1901M', ['A PAR - BUR'])
        self.play('F1901M', ['A PAR - BUR'])
        self.game.set_current_phase('S1902M')
        feedback = self.store.previous(self.key, self.game, 'FRANCE')
        self.assertEqual(feedback['failed_moves'][0]['turns_in_a_row'], 2)
        self.assertEqual(len(feedback['earlier_turns']), 1)

    def stuck_player(self, orders, answers, baseline, **options):
        for phase in ['S1901M', 'F1901M']:
            self.play(phase, orders)
        self.game.set_current_phase('S1902M')
        seen = []
        model = Mock()
        replies = iter(answers)
        model.orders.side_effect = lambda position: (seen.append(json.loads(json.dumps(position))), next(replies))[1]
        player = Player(model, feedback=self.store, log=lambda _: None, **options)
        player.begin_turn('http://test/api.php', 5, self.game, 'FRANCE')
        with patch('ai_bot.player.choose_orders', return_value=baseline):
            return player(self.game, 'FRANCE'), seen

    def test_removes_a_failing_move_that_no_unit_can_support(self):
        stuck = ['F BRE - MAO', 'A PAR H', 'A MAR H']
        result, seen = self.stuck_player(stuck, [['F BRE H', 'A PAR H', 'A MAR H']], stuck)
        self.assertEqual(result, ['F BRE H', 'A PAR H', 'A MAR H'])
        self.assertNotIn('F BRE - MAO', seen[0]['legal_orders']['F BRE'])
        self.assertEqual(seen[0]['baseline_orders'], ['F BRE H', 'A PAR H', 'A MAR H'])
        self.assertEqual(seen[0]['previous_turn']['removed_failed_moves'], ['F BRE - MAO'])

    def test_a_supportable_move_may_be_retried_with_support(self):
        stuck = ['A PAR - BUR', 'A MAR H', 'F BRE H']
        supported = ['A PAR - BUR', 'A MAR S A PAR - BUR', 'F BRE H']
        result, seen = self.stuck_player(stuck, [supported], stuck)
        self.assertEqual(result, supported)
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]['baseline_orders'], ['A PAR H', 'A MAR H', 'F BRE H'])

    def test_asks_again_after_an_unsupported_retry(self):
        stuck = ['A PAR - BUR', 'A MAR H', 'F BRE H']
        other = ['A PAR - PIC', 'A MAR H', 'F BRE H']
        result, seen = self.stuck_player(stuck, [stuck, other], stuck)
        self.assertEqual(result, other)
        self.assertEqual(len(seen), 2)
        offered = [o for rows in seen[1]['legal_orders'].values() for o in rows]
        self.assertFalse([o for o in offered if 'A PAR - BUR' in o])

    def test_a_removed_move_chosen_anyway_falls_back_without_it(self):
        stuck = ['F BRE - MAO', 'A PAR H', 'A MAR H']
        result, _ = self.stuck_player(stuck, [stuck], stuck)
        self.assertEqual(result, ['F BRE H', 'A PAR H', 'A MAR H'])

    def test_save_failure_does_not_turn_successful_submission_into_error(self):
        messages = []
        player = Player(Mock(), feedback=self.store, log=messages.append)
        player.begin_turn('http://test/api.php', 5, self.game, 'FRANCE')
        with patch.object(self.store, 'save', side_effect=OSError('private path')):
            player.submitted(self.game, 'FRANCE', self.orders)
        self.assertIn('could not be saved', messages[0])
        self.assertNotIn('private path', messages[0])
