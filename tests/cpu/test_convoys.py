"""webDiplomacy needs a fleet chain with convoy orders, and refused orders must not stall a seat."""
import copy
import unittest
from unittest.mock import patch
from diplomacy import Game
from cpu_bot.board import Board
from cpu_bot.client import run
from tests.cpu.test_bot import VARIANT, byname, snapshot


def board_with(**units):
    engine = Game()
    state = engine.get_state()
    state['units'] = {power: units.get(power, []) for power in state['units']}
    engine.set_state(state)
    context, public = snapshot(engine)
    return Board(context, public, VARIANT)


def path_of(*names):
    return [byname(name) for name in names]


class ConvoyPathTests(unittest.TestCase):
    def test_support_of_another_powers_convoyed_army(self):
        # The order that stalled a live game: Smyrna supports Sevastopol into Constantinople.
        board = board_with(AUSTRIA=['A SEV'], TURKEY=['A SMY', 'F BLA', 'A ANK'])
        row = board.translate('A SMY S A SEV - CON', 6)
        self.assertEqual(row['convoyPath'], path_of('Sevastopol', 'Black Sea'))

    def test_convoy_and_convoyed_move(self):
        board = board_with(ENGLAND=['A LON', 'F NTH'])
        chain = path_of('London', 'North Sea')
        self.assertEqual(board.translate('A LON - NWY VIA', 1)['convoyPath'], chain)
        self.assertEqual(board.translate('F NTH C A LON - NWY', 1)['convoyPath'], chain)

    def test_chain_of_several_fleets_includes_the_convoying_fleet(self):
        board = board_with(ENGLAND=['A LON', 'F ENG', 'F MAO', 'F WES'])
        chain = path_of('London', 'English Channel', 'Mid-Atlantic Ocean', 'Western Mediterranean')
        for fleet in ('ENG', 'MAO', 'WES'):
            self.assertEqual(board.translate(f'F {fleet} C A LON - TUN', 1)['convoyPath'], chain)

    def test_longest_chain_searched_has_seven_fleets(self):
        fleets = ['F BAR', 'F NWG', 'F NAO', 'F MAO', 'F WES', 'F TYS', 'F ION', 'F EAS']
        board = board_with(RUSSIA=['A STP'] + fleets)
        chain = path_of('St. Petersburg', 'Barents Sea', 'Norwegian Sea', 'North Atlantic Ocean',
                        'Mid-Atlantic Ocean', 'Western Mediterranean', 'Tyrrhenian Sea', 'Ionian Sea')
        self.assertEqual(board.translate('A STP - APU VIA', 7)['convoyPath'], chain)
        # Smyrna needs an eighth fleet.
        self.assertNotIn('convoyPath', board.translate('A STP - SMY VIA', 7))

    def test_supporting_fleet_is_not_part_of_the_chain(self):
        board = board_with(ENGLAND=['A LON', 'F NTH', 'F ENG'])
        # North Sea supports the army that the Channel carries to Belgium.
        row = board.translate('F NTH S A LON - BEL', 1)
        self.assertEqual(row['convoyPath'], path_of('London', 'English Channel'))

    def test_orders_without_a_convoy_carry_no_chain(self):
        board = board_with(FRANCE=['A PAR', 'A MAR', 'A PIC', 'F BRE'])
        for order in ('A PAR S A MAR - BUR', 'A PAR - BUR', 'A PAR S F BRE', 'A PAR H',
                      'A PAR S F BRE - ENG'):
            self.assertNotIn('convoyPath', board.translate(order, 2), order)
        # No fleet at sea, so there is nothing to send.
        self.assertNotIn('convoyPath', board.translate('A PAR S A PIC - LON', 2))


class RefusedOrderTests(unittest.TestCase):
    def submit(self, accept, selector=None, **settings):
        context, public = snapshot()
        posts, logs, ready, confirmed = [], [], [], []

        class Fake:
            url = 'http://webdip.local/api.php'
            def __init__(self, *args): pass
            def context(self, _):
                result = copy.deepcopy(context)
                if ready:
                    result['member']['orderStatus'] = ['Ready', 'Completed']
                return result
            def public_file(self, file): return public if 'game.json' in file['url'] else VARIANT
            def request(self, url, private, payload):
                posts.append(copy.deepcopy(payload))
                if payload['ready'] == 'Yes':
                    ready.append(True)
                return payload['orders'] if accept(payload['orders']) else []

        class AllHold:
            def __call__(self, game, power): return [u + ' H' for u in game.get_units(power)]
            def submitted(self, game, power, orders): confirmed.append(orders)

        config = dict(api_url=Fake.url, api_keys=dict(bot1='a' * 64), game_ids=[5], **settings)
        code = run(config, submit=True, log=logs.append, client_class=Fake, order_selector=selector or AllHold())
        return code, posts, logs, confirmed

    def test_dumbbot_orders_replace_refused_ones(self):
        code, posts, logs, confirmed = self.submit(
            lambda rows: any(row['type'] != 'Hold' for row in rows))
        self.assertEqual(code, 0, logs)
        self.assertEqual([p['ready'] for p in posts], ['No', 'No', 'Yes'])
        self.assertTrue(any('trying DumbBot orders' in line for line in logs), logs)
        self.assertFalse(all(order.endswith(' H') for order in confirmed[0]))

    def test_holds_saved_unready_when_dumbbot_is_refused_too(self):
        def moves(game, power):
            first, *rest = game.get_units(power)
            target = game.get_all_possible_orders()[first.split()[1]]
            return [next(o for o in target if ' - ' in o)] + [u + ' H' for u in rest]
        # The server takes nothing but a plan made entirely of holds.
        code, posts, logs, confirmed = self.submit(
            lambda rows: all(row['type'] == 'Hold' for row in rows), selector=moves)
        self.assertEqual(code, 1)
        self.assertEqual([p['ready'] for p in posts], ['No', 'No', 'No'])
        self.assertTrue(all(row['type'] == 'Hold' for row in posts[-1]['orders']))
        self.assertEqual(len(posts[-1]['orders']), len(posts[0]['orders']))
        self.assertTrue(any('saved all holds, left unready' in line for line in logs), logs)
        self.assertFalse(confirmed)

    def test_reports_when_holds_are_refused_as_well(self):
        code, posts, logs, confirmed = self.submit(lambda rows: False)
        self.assertEqual(code, 1)
        self.assertEqual([p['ready'] for p in posts], ['No', 'No', 'No'])
        self.assertTrue(any('could not save all holds' in line for line in logs), logs)
        self.assertFalse(confirmed)

    def test_same_orders_in_another_sequence_are_not_resent(self):
        def holds(game, power):
            return [u + ' H' for u in game.get_units(power)]
        with patch('cpu_bot.client.choose_orders', lambda game, power: holds(game, power)[::-1]):
            code, posts, logs, _ = self.submit(lambda rows: False, selector=holds)
        self.assertEqual(code, 1)
        self.assertEqual([p['ready'] for p in posts], ['No'])
        self.assertFalse(any('trying DumbBot orders' in line for line in logs), logs)

    def test_disabled_fallback_sends_nothing_else(self):
        code, posts, _, _ = self.submit(lambda rows: False, fallback_to_dumbbot=False)
        self.assertEqual(code, 1)
        self.assertEqual([p['ready'] for p in posts], ['No'])


if __name__ == '__main__':
    unittest.main()
