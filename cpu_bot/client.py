"""Run once for cron; private keys are never used when fetching public files."""
import hashlib
import json
import random
import re
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin, urlsplit
from urllib.request import Request, HTTPRedirectHandler, build_opener
from .board import Board
from .lookahead import make_player, valid_settings
from .strategy import choose_orders
from .tuned import player_from_file


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self, url, key):
        self.url, self.key = url, key
        self.opener = build_opener(NoRedirect())

    def request(self, url, private=False, payload=None):
        headers = {'Accept': 'application/json', 'User-Agent': 'CPU-DumbBot/1'}
        if private:
            headers['Authorization'] = 'Bearer ' + self.key
        body = None
        if payload is not None:
            body = json.dumps(payload).encode()
            headers['Content-Type'] = 'application/json'
        try:
            with self.opener.open(Request(url, data=body, headers=headers), timeout=15) as response:
                return json.load(response)
        except HTTPError as error:
            raise ValueError('HTTP request failed: ' + str(error.code)) from None
        except URLError:
            raise ValueError('Cannot connect to webDiplomacy') from None

    def context(self, game_id):
        result = self.request(self.url + '?' + urlencode({'route': 'game/playercontext', 'gameID': game_id, 'orders': 1}), True)
        if result.get('schema') != 1 or result.get('game', {}).get('gameID') != game_id:
            raise ValueError('Unexpected API context')
        return result

    def public_file(self, file):
        path = file['url']
        if not re.fullmatch(r'(cache/games/[0-9/]+/game|variants/Classic/cache/variant)\.json', path):
            raise ValueError('Unexpected public file path')
        return self.request(urljoin(self.url, path) + '?' + urlencode({'v': file['version']}))


def validate_config(config):
    url = urlsplit(config.get('api_url', ''))
    if (url.scheme not in ('http', 'https') or not url.hostname or url.username or url.password
            or url.query or url.fragment or not url.path.endswith('/api.php')):
        raise ValueError('api_url must end in /api.php')
    keys = config.get('api_keys')
    if not isinstance(keys, dict) or not keys or any(not isinstance(k, str) or not re.fullmatch(r'[a-fA-F0-9]{64}', k) for k in keys.values()):
        raise ValueError('api_keys must contain 64-character hexadecimal keys')
    ids = config.get('game_ids')
    if not isinstance(ids, list) or any(type(i) is not int or i < 1 for i in ids):
        raise ValueError('game_ids must contain positive integers')
    weights = config.get('dumbbot_weights', {})
    if (not isinstance(weights, dict) or any(label not in keys or not isinstance(path, str) or not path
                                             for label, path in weights.items())):
        raise ValueError('dumbbot_weights must map api_keys labels to weight file paths')
    search = config.get('search_seats', {})
    if (not isinstance(search, dict)
            or any(label not in keys or not valid_settings(settings) for label, settings in search.items())):
        raise ValueError('search_seats must map api_keys labels to search settings')
    if set(search) & set(weights):
        raise ValueError('A seat cannot be in both search_seats and dumbbot_weights')
    return config


def playable(context):
    game, member = context['game'], context.get('member') or {}
    return (context.get('viewer', {}).get('isMember') and game.get('variantID') == 1
            and game.get('gameOver') == 'No' and game.get('pressType') == 'NoPress'
            and game.get('processStatus') == 'Not-processing'
            and game.get('phase') in ('Diplomacy', 'Retreats', 'Builds')
            and member.get('status') == 'Playing' and 'Ready' not in member.get('orderStatus', [])
            and 'None' not in member.get('orderStatus', [])
            and 'Pause' not in member.get('votes', []))


def orders_match(expected, saved):
    """Build/removal placeholders have no unit territory; Wait can expand to several rows."""
    def signature(row):
        kind = row['type']
        free = kind in ('Build Army', 'Build Fleet', 'Destroy', 'Wait')
        return (kind, 0 if free else (row.get('terrID') or 0), row.get('toTerrID') or 0,
                row.get('fromTerrID') or 0, row.get('viaConvoy') in ('Yes', True))
    from collections import Counter
    wanted = Counter(signature(row) for row in expected)
    actual = Counter(signature(row) for row in saved)
    wait = ('Wait', 0, 0, 0, False)
    if wanted[wait] and actual[wait] >= wanted[wait]:
        actual[wait] = wanted[wait]
    return actual == wanted


def order_diff(expected, saved):
    """Describe order rows that differ, for diagnosing rejected orders (public game data only)."""
    def row(r):
        return (f"{r.get('type')} {r.get('terrID')}>{r.get('toTerrID')}"
                f" from {r.get('fromTerrID')} via {r.get('viaConvoy')}")
    if not isinstance(saved, list):
        return ' (server returned no order list)'
    want = [row(r) for r in expected]
    have = [row(r) for r in saved if isinstance(r, dict)]
    missing = [r for r in want if r not in have]
    extra = [r for r in have if r not in want]
    return f" | sent-not-saved: {missing[:6]} | saved-not-sent: {extra[:6]}"


def run(config, submit=False, log=print, client_class=Client, order_selector=None):
    if order_selector is None:
        order_selector = choose_orders
    validate_config(config)
    errors = 0
    # Seats named in dumbbot_weights or search_seats do not use the order_selector.
    tuned = {label: player_from_file(Path(path).expanduser())
             for label, path in config.get('dumbbot_weights', {}).items()}
    # Seats named in search_seats play DumbBot with lookahead search.
    tuned.update({label: make_player(**settings)
                  for label, settings in config.get('search_seats', {}).items()})
    if not config['game_ids']:
        log('No game IDs configured; no orders sent.')
    for label, key in config['api_keys'].items():
        client = client_class(config['api_url'], key)
        selector = tuned.get(label, order_selector)
        for game_id in config['game_ids']:
            try:
                context = client.context(game_id)
                if not playable(context):
                    log(f'{label} game {game_id}: skipped')
                    continue
                game = context['game']
                slots = (context.get('orders') or {}).get('orders')
                if game['phase'] in ('Builds', 'Retreats') and slots == []:
                    log(f'{label} game {game_id}: skipped (no orders required)')
                    continue
                board = Board(context, client.public_file(context['files']['game']), client.public_file(context['files']['variant']))
                country = context['member']['countryID']
                power = board.countries[country]
                if hasattr(selector, 'begin_turn'):
                    selector.begin_turn(config['api_url'], game_id, board.game, power)
                random.seed(int.from_bytes(hashlib.sha256(f'{game_id}:{country}:{game["turn"]}:{game["phase"]}'.encode()).digest(), 'big'))
                orders = selector(board.game, power)
                # webDiplomacy caps builds at the number of free home centers.
                # The engine can append WAIVE for additional unavailable builds.
                if game['phase'] == 'Builds' and isinstance(slots, list):
                    orders = orders[:len(slots)]
                payload = {k: game[k] for k in ('gameID', 'turn', 'phase')}
                payload.update(countryID=country, ready='Yes', orders=[board.translate(o, country) for o in orders])
                if submit:
                    # Recheck the snapshot before writing; the server also rejects stale turn/phase.
                    latest = client.context(game_id)
                    if not playable(latest) or any(latest['game'][k] != game[k] for k in ('turn', 'phase')):
                        raise ValueError('Game changed before submission; retry next run')
                    payload['ready'] = 'No'
                    received = client.request(client.url + '?route=game/orders', True, payload)
                    accepted = isinstance(received, list) and orders_match(payload['orders'], received)
                    if (not accepted and isinstance(received, list) and game['phase'] == 'Diplomacy'
                            and config.get('fallback_to_dumbbot', True) is True):
                        # A seat repeating an order the server refuses would otherwise stall the game.
                        replacement = choose_orders(board.game, power)
                        if sorted(replacement) != sorted(orders):
                            log(f'{label} game {game_id}: server did not save {orders}; trying DumbBot orders'
                                + order_diff(payload['orders'], received))
                            orders = replacement
                            payload['orders'] = [board.translate(o, country) for o in orders]
                            received = client.request(client.url + '?route=game/orders', True, payload)
                            accepted = isinstance(received, list) and orders_match(payload['orders'], received)
                            if not accepted:
                                # The server keeps whichever rows it accepts, so two refused
                                # plans can leave a mix of both. Overwrite it with holds.
                                refused = order_diff(payload['orders'], received)
                                holds = [unit + ' H' for unit in board.game.get_units(power)]
                                payload['orders'] = [board.translate(o, country) for o in holds]
                                received = client.request(client.url + '?route=game/orders', True, payload)
                                held = isinstance(received, list) and orders_match(payload['orders'], received)
                                raise ValueError('Server did not save the DumbBot orders; '
                                                  + ('saved all holds, ' if held else 'could not save all holds, ')
                                                  + 'left unready' + refused)
                    if not accepted:
                        raise ValueError('Server did not save the requested orders; left unready'
                                          + order_diff(payload['orders'], received))
                    payload['ready'] = 'Yes'
                    client.request(client.url + '?route=game/orders', True, payload)
                    saved = client.context(game_id)
                    if (saved['game']['turn'], saved['game']['phase']) == (game['turn'], game['phase']):
                        status = saved['member']['orderStatus']
                        if not {'Ready', 'Completed'}.issubset(status):
                            raise ValueError('Server did not confirm complete, ready orders')
                    log(f'{label} game {game_id}: submitted {orders}')
                    if hasattr(selector, 'submitted'):
                        selector.submitted(board.game, power, orders)
                else:
                    log(f'{label} game {game_id}: dry run {json.dumps(payload)}')
            except (ValueError, KeyError, TypeError, OSError) as error:
                errors += 1
                message = str(error)
                for secret in config['api_keys'].values():
                    message = message.replace(secret, '[REDACTED]')
                log(f'{label} game {game_id}: ERROR {message}')
    return 1 if errors else 0

