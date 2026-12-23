"""Primary quote source: guanlan-compute public history shards.

Yahoo rate-limits GitHub runner IPs after a few hundred symbols, which left
valid coverage under the 50% publication gate. The public history library is
rebuilt nightly by guanlan-compute and already holds 5y bars for the whole
SP500+TSX60 universe, so scan from it and only fall back to Yahoo/Nasdaq for
the handful of symbols whose history has not reached the scan date yet.
"""
import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from urllib.request import Request, urlopen

BASE = 'https://raw.githubusercontent.com/jitrocky/guanlan-compute/main/free/history/'
_ALPHABET = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_'
_INDEX = {ch: i for i, ch in enumerate(_ALPHABET)}


def _get_json(url):
    req = Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'})
    with urlopen(req, timeout=60) as response:
        return json.load(response)


def _dec_all(text, signed=False):
    values, acc, shift = [], 0, 0
    for ch in text:
        idx = _INDEX.get(ch)
        if idx is None:
            raise ValueError(f'非法编码字符 {ch!r}')
        acc |= (idx & 31) << shift
        if idx >= 32:
            shift += 5
            continue
        values.append((acc >> 1) if acc % 2 == 0 else -((acc + 1) >> 1)) if signed else values.append(acc)
        acc = shift = 0
    if shift:
        raise ValueError('varint 字符串截断')
    return values


def _decode_bars(record):
    scale, n = record['scale'], record['n']
    deltas = _dec_all(record['d'])
    closes = _dec_all(record['c'], signed=True)
    opens = _dec_all(record['o'], signed=True)
    highs, lows = _dec_all(record['h']), _dec_all(record['l'])
    volumes = _dec_all(record['v'])
    if not (len(deltas) == n - 1 and len(closes) == len(opens)
            == len(highs) == len(lows) == len(volumes) == n):
        raise ValueError('varint 记录列长度与 n 不一致')
    bars = []
    ordinal = date.fromisoformat(record['first']).toordinal()
    close_i = 0
    for i in range(n):
        if i:
            ordinal += deltas[i - 1]
            close_i += closes[i]
        else:
            close_i = closes[0]
        bars.append({'date': date.fromordinal(ordinal).isoformat(),
                     'open': (close_i + opens[i]) / scale,
                     'high': (close_i + highs[i]) / scale,
                     'low': (close_i - lows[i]) / scale,
                     'close': close_i / scale,
                     'volume': 0 if volumes[i] == 0 else volumes[i] - 1})
    if bars and bars[-1]['date'] != record['last']:
        raise ValueError('varint 末根日期与 last 不一致')
    return bars


def preload(members, scan_date):
    """Return {symbol: quote-dict} for members whose history reaches scan_date.

    At 21:00 Toronto the history library may still hold yesterday (guanlan
    compute finishes later), so poll until coverage is high or the wait
    budget runs out, then let the caller fall back per-symbol.
    """
    wait = int(os.getenv('HISTORY_WAIT_SECONDS', '2700'))
    deadline = time.time() + wait
    while True:
        try:
            index = _get_json(BASE + 'index.json')
        except Exception as exc:
            print(f'history index unavailable: {exc}', flush=True)
            return {}
        symbols = index.get('symbols', {})
        ready = [m for m in members
                 if (symbols.get(m['symbol']) or {}).get('last', '') >= scan_date]
        print(f'history coverage {len(ready)}/{len(members)} for {scan_date}', flush=True)
        if len(ready) >= len(members) * 0.9 or time.time() >= deadline:
            break
        time.sleep(120)
    if not ready:
        return {}
    shards = sorted({symbols[m['symbol']]['shard'] for m in ready})
    with ThreadPoolExecutor(max_workers=8) as pool:
        fetched = dict(zip(shards, pool.map(
            lambda n: _get_json(f'{BASE}shard-{n:03d}.json'), shards)))
    now = datetime.now(timezone.utc).isoformat()
    quotes = {}
    for member in ready:
        symbol = member['symbol']
        meta = symbols[symbol]
        record = fetched[meta['shard']]['symbols'].get(symbol)
        if not record:
            continue
        try:
            bars = [b for b in _decode_bars(record) if b['date'] <= scan_date]
        except Exception as exc:
            print(f'history decode failed {symbol}: {exc}', flush=True)
            continue
        if not bars or bars[-1]['date'] != scan_date:
            continue
        quotes[symbol] = {'symbol': symbol, 'name': member.get('name', symbol),
                          'currency': meta.get('currency') or record.get('currency'),
                          'bars': bars, 'source': '观澜公开历史库日线',
                          'dataStatus': 'complete', 'dataWarning': '',
                          'fetchedAt': now}
    print(f'history quotes ready {len(quotes)}/{len(members)}', flush=True)
    return quotes
