"""Remember confirmed submissions; report observations, never inferred adjudication."""
import hashlib
import json
import os
import tempfile
from pathlib import Path


# Movement turns remembered for each seat.
REMEMBERED = 4


def season_before(phase):
    """The movement phase before ``phase``: S1902M -> F1901M, F1902M -> S1902M."""
    return ('S' + phase[1:5] + 'M' if phase[0] == 'F'
            else 'F' + str(int(phase[1:5]) - 1) + 'M')


def valid_turn(row):
    return (isinstance(row, dict) and isinstance(row.get('phase'), str)
            and isinstance(row.get('orders'), list)
            and all(isinstance(o, str) for o in row['orders']))


def remembered_turns(row):
    """The saved turns for a seat, newest first, skipping anything malformed."""
    if not valid_turn(row):
        return []
    earlier = row.get('history')
    return [row] + [turn for turn in (earlier if isinstance(earlier, list) else []) if valid_turn(turn)]


def own_supports(orders, move):
    """How many of ``orders`` support ``move`` (for example ``A BUD - RUM``)."""
    unit_type, location, _, destination = move.split()[:4]
    count = 0
    for order in orders:
        words = order.split()
        count += (len(words) == 7 and words[2] == 'S' and words[3:6] == [unit_type, location, '-']
                  and words[6][:3] == destination[:3])
    return count


def failed_moves(turns, units):
    """Moves from the latest turn whose unit is still where it started.

    ``turns_in_a_row`` counts the consecutive turns that submitted the same move.
    """
    result = []
    for order in turns[0]['orders']:
        words = order.split()
        if len(words) < 4 or words[2] != '-' or ' '.join(words[:2]) not in units:
            continue
        repeats = 0
        for turn in turns:
            if order not in turn['orders']:
                break
            repeats += 1
        result.append({'order': order, 'turns_in_a_row': repeats,
                       'own_supports_last_time': own_supports(turns[0]['orders'], order)})
    return result


class Feedback:
    def __init__(self, path):
        self.path = Path(path)

    def key(self, server, game_id, power):
        return hashlib.sha256(f'{server}:{game_id}:{power}'.encode()).hexdigest()

    def read(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
            return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def previous(self, key, game, power):
        row = self.read().get(key)
        phase = game.get_current_phase()
        if not isinstance(row, dict):
            return None
        # Only compare the immediately preceding movement season. Missing or stale
        # records do not become a purported result for some later turn.
        previous = season_before(phase)
        if row.get('phase') != previous:
            return None
        if (not isinstance(row.get('orders'), list)
                or not all(isinstance(o, str) for o in row['orders'])
                or not isinstance(row.get('centers'), list)
                or not all(isinstance(c, str) for c in row['centers'])):
            return None
        current = set(game.get_units(power))
        moves = []
        for order in row['orders']:
            words = order.split()
            if len(words) >= 4 and words[2] == '-':
                destination = words[3]
                moves.append({'order': order, 'own_unit_at_destination': any(
                    u.split()[0] == words[0] and u.split()[1][:3] == destination[:3]
                    for u in current)})
        centers = set(game.powers[power].centers)
        # Only an unbroken run of movement turns counts; stop at the first gap.
        turns, expected = [], previous
        for turn in remembered_turns(row):
            if turn['phase'] != expected:
                break
            turns.append(turn)
            expected = season_before(expected)
        return {'phase': previous, 'submitted_orders': row['orders'],
                'move_observations': moves,
                'failed_moves': failed_moves(turns, current),
                'earlier_turns': [{'phase': turn['phase'], 'submitted_orders': turn['orders']}
                                  for turn in turns[1:REMEMBERED]],
                'centers_gained': sorted(centers - set(row['centers'])),
                'centers_lost': sorted(set(row['centers']) - centers),
                'limits': 'Board observations only; not adjudicator results. Retreats and '
                          'builds may intervene. Spring moves do not transfer center ownership.'}

    def save(self, key, game, power, orders):
        data = self.read()
        phase = game.get_current_phase()
        earlier = [{'phase': turn['phase'], 'orders': turn['orders']}
                   for turn in remembered_turns(data.get(key)) if turn['phase'] != phase]
        data[key] = {'phase': phase, 'orders': orders,
                     'centers': sorted(game.powers[power].centers),
                     'history': earlier[:REMEMBERED - 1]}
        # Atomic replacement avoids partially written feedback after interruption.
        fd, temporary = tempfile.mkstemp(dir=self.path.parent, suffix='.private.json')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as output:
                json.dump(data, output)
            os.replace(temporary, self.path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
