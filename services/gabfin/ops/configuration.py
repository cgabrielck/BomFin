"""Explicit dotenv parsing and per-process settings; never print values."""
from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from types import MappingProxyType
from collections.abc import Mapping


BROKER_NAMES = frozenset(('APP_ENV', 'APCA_PAPER', 'APCA_API_KEY_ID', 'APCA_API_SECRET_KEY'))
MARKET_NAMES = frozenset(('MASSIVE_BASE_URL', 'MASSIVE_API_KEY', 'MASSIVE_WS_PATH',
                          'MASSIVE_MAX_SUBSCRIPTIONS', 'MASSIVE_REST_QPM'))
RESEARCH_NAMES = frozenset(('LLM_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL',
                            'LLM_TIMEOUT_SECONDS', 'FRED_API_KEY',
                            'LLM_BUDGET_CONFIG', 'LLM_BUDGET_LEDGER',
                            'FINNHUB_API_KEY', 'NEWS_CACHE_TTL_SECONDS',
                            'NEWS_TRANSLATE_ENABLED', 'NEWS_TRANSLATE_DAILY_CAP',
                            'NEWS_TRANSLATE_MODEL', 'CHAT_VISION_ENABLED'))
TELEGRAM_NAMES = frozenset(('TELEGRAM_BOT_TOKEN', 'TELEGRAM_CHAT_ID', 'TELEGRAM_INTERACTIVE_ENABLED'))
SUPPORTED = BROKER_NAMES | MARKET_NAMES | RESEARCH_NAMES | TELEGRAM_NAMES


def _read_file(path):
    try:
        path = Path(path)
        if path.is_symlink() or path.stat().st_size > 65536:
            raise ValueError()
        parsed = {}
        for line in path.read_text(encoding='utf-8-sig').splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            key, separator, value = line.partition('=')
            key, value = key.strip(), value.strip()
            if not separator or not re.fullmatch(r'[A-Z][A-Z0-9_]*', key):
                raise ValueError()
            if key not in SUPPORTED:
                continue
            if key in parsed:
                raise ValueError()
            if value.startswith(('"', "'")):
                if len(value) < 2 or value[-1] != value[0]:
                    raise ValueError()
                value = value[1:-1]
            elif any(char.isspace() for char in value):
                raise ValueError()
            if any(ord(char) < 32 for char in value):
                raise ValueError()
            parsed[key] = value
        return parsed
    except (OSError, UnicodeError, ValueError):
        raise ValueError('paper_environment_invalid') from None


def load_environment(path, *, environ=None):
    """Load known names atomically, preserving explicit process settings."""
    target = os.environ if environ is None else environ
    parsed = _read_file(path)
    loaded = 0
    added = []
    try:
        for key, value in parsed.items():
            if key not in target:
                added.append(key)
                target[key] = value
                loaded += 1
    except Exception:
        for key in reversed(added):
            target.pop(key, None)
        raise ValueError('paper_environment_invalid') from None
    return dict(status='loaded', loaded_count=loaded, preserved_count=len(parsed) - loaded)


@dataclass(frozen=True)
class ServiceEnvironment:
    _values: Mapping[str, str] = field(repr=False)

    def for_component(self, component):
        names = {
            'api': MARKET_NAMES | RESEARCH_NAMES,
            'account': BROKER_NAMES,
            'executor': BROKER_NAMES | MARKET_NAMES,
            'telegram': TELEGRAM_NAMES | MARKET_NAMES | RESEARCH_NAMES,
        }[component]
        return {name: self._values[name] for name in names if name in self._values}


def collect_environment(path=None, *, environ=None):
    """Collect without installing broker secrets into the hosting process."""
    process = os.environ if environ is None else environ
    values = _read_file(path) if path is not None else {}
    values.update({name: process[name] for name in SUPPORTED if name in process})
    return ServiceEnvironment(MappingProxyType(values))
