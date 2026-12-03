"""DumbBot with adjustable weights, leaving the original ruleset file untouched.

``multipliers`` maps a ruleset constant to a factor. A number constant is
multiplied; a list constant (the proximity weights) is multiplied item by item.
Each call to ``load_rules`` makes a separate copy of the module, so several
weight sets can play in one process without affecting each other or the
standard DumbBot that ``cpu_bot.strategy`` uses.
"""
import importlib.util
import itertools
import json
from pathlib import Path

from .fast_factors import accelerate
from .strategy import choose_orders

_path = Path(__file__).resolve().parents[1] / 'diplomacy_research/players/rulesets/dumbbot_ruleset.py'
_counter = itertools.count()

# Constants the tuner may change. PLAY_ALTERNATIVE is a probability and is clamped to 0..1.
TUNABLE = [
    'SPRING_PROXIMITY_ATTACK_WEIGHT', 'FALL_PROXIMITY_ATTACK_WEIGHT',
    'SPRING_PROXIMITY_DEFENSE_WEIGHT', 'FALL_PROXIMITY_DEFENSE_WEIGHT',
    'SPRING_PROXIMITY_WEIGHTS', 'FALL_PROXIMITY_WEIGHTS',
    'BUILD_PROXIMITY_WEIGHTS', 'REMOVE_PROXIMITY_WEIGHTS',
    'SPRING_STRENGTH_WEIGHT', 'FALL_STRENGTH_WEIGHT',
    'SPRING_COMPETITION_WEIGHT', 'FALL_COMPETITION_WEIGHT',
    'BUILD_DEFENSE_WEIGHT', 'REMOVE_DEFENSE_WEIGHT', 'PLAY_ALTERNATIVE',
]


def load_rules(multipliers=None):
    """Return a fresh copy of the DumbBot ruleset with the multipliers applied."""
    spec = importlib.util.spec_from_file_location(f'tuned_dumbbot_{next(_counter)}', _path)
    rules = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rules)
    accelerate(rules)
    for name, factor in (multipliers or {}).items():
        if name not in TUNABLE:
            raise ValueError(f'{name} is not a tunable constant')
        base = getattr(rules, name)
        if isinstance(base, list):
            setattr(rules, name, [item * factor for item in base])
        elif name == 'PLAY_ALTERNATIVE':
            setattr(rules, name, min(1.0, max(0.0, base * factor)))
        else:
            setattr(rules, name, base * factor)
    return rules


def player_from_file(path):
    """A tournament player using multipliers saved as JSON."""
    multipliers = json.loads(Path(path).read_text(encoding='utf-8'))
    if (not isinstance(multipliers, dict)
            or any(type(v) not in (int, float) or not 0 < v < 100 for v in multipliers.values())):
        raise ValueError('weights file must map constant names to multipliers between 0 and 100')
    rules = load_rules(multipliers)
    return lambda game, power: choose_orders(game, power, rules=rules)
