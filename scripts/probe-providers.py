"""Connectivity probe for the LLM and FRED settings.

Prints only status words, latency and HTTP codes. Never prints a key,
a full URL or a response body. Run after filling .env:

    .venv\\Scripts\\python.exe scripts\\probe-providers.py
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ENV_NAMES = ('LLM_BASE_URL', 'LLM_API_KEY', 'LLM_MODEL', 'LLM_TIMEOUT_SECONDS', 'FRED_API_KEY')


def load_env() -> None:
    """Load only the known names, and only if the process has not set them."""
    path = ROOT / '.env'
    if not path.exists():
        return
    for line in path.read_text(encoding='utf-8-sig').splitlines():
        name, sep, value = line.partition('=')
        name = name.strip()
        if sep and name in ENV_NAMES and name not in os.environ:
            os.environ[name] = value.strip()


def mask(text: str, secrets: list[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, '***')
    return text


def probe_llm() -> bool:
    base = os.environ.get('LLM_BASE_URL', '').rstrip('/')
    key = os.environ.get('LLM_API_KEY', '')
    model = os.environ.get('LLM_MODEL', '')
    if not (base and key and model):
        print('LLM: FAIL - LLM_BASE_URL, LLM_API_KEY or LLM_MODEL is empty')
        return False
    parts = urllib.parse.urlsplit(base)
    if parts.scheme != 'https' or not parts.hostname:
        print('LLM: FAIL - LLM_BASE_URL must be https with a host')
        return False
    timeout = float(os.environ.get('LLM_TIMEOUT_SECONDS', '60'))
    body = json.dumps({
        'model': model,
        'messages': [
            {'role': 'system', 'content': 'Reply with JSON only.'},
            {'role': 'user', 'content': 'Return {"ok": true} and nothing else.'},
        ],
        'temperature': 0,
        'max_tokens': 32,
        'response_format': {'type': 'json_object'},
    }).encode('utf-8')
    request = urllib.request.Request(
        f'{base}/chat/completions', data=body, method='POST',
        headers={'Authorization': f'Bearer {key}', 'Content-Type': 'application/json'},
    )
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            raw = response.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as error:
        print(f'LLM: FAIL - HTTP {error.code} (check model name, key, or quota)')
        return False
    except Exception as error:  # noqa: BLE001 - report type only
        print(f'LLM: FAIL - {type(error).__name__}')
        return False
    elapsed = time.monotonic() - started
    try:
        content = json.loads(raw)['choices'][0]['message']['content']
        parsed = json.loads(content)
        json_ok = isinstance(parsed, dict)
    except (KeyError, IndexError, TypeError, json.JSONDecodeError):
        json_ok = False
    print(f'LLM: HTTP {status}, {elapsed:.1f}s, JSON output {"OK" if json_ok else "NOT VALID"}')
    return json_ok


def probe_fred() -> bool:
    key = os.environ.get('FRED_API_KEY', '')
    if not key:
        print('FRED: FAIL - FRED_API_KEY is empty')
        return False
    query = urllib.parse.urlencode({
        'series_id': 'DGS10', 'file_type': 'json', 'api_key': key,
        'sort_order': 'desc', 'limit': '1',
    })
    url = f'https://api.stlouisfed.org/fred/series/observations?{query}'
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            payload = json.loads(response.read().decode('utf-8', 'replace'))
            ok = bool(payload.get('observations'))
            print(f'FRED: HTTP {response.status}, observations {"OK" if ok else "EMPTY"}')
            return ok
    except urllib.error.HTTPError as error:
        print(f'FRED: FAIL - HTTP {error.code} (check key)')
    except Exception as error:  # noqa: BLE001 - report type only
        print(f'FRED: FAIL - {type(error).__name__}')
    return False


def main() -> int:
    load_env()
    results = [probe_llm(), probe_fred()]
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
