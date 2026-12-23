"""Export allowlisted daily candidates for a website/GitHub archive (no holdings)."""
import argparse
import csv
import io
import json
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FIELDS = ['direction', 'group', 'symbol', 'name', 'currency', 'dataDate',
          'quoteSource', 'lastClose', 'priceEma13', 'entry', 'target', 'targetPct',
          'targetMethod', 'channelUpper', 'channelLower', 'swingStop',
          'swingShares', 'atrStop', 'atrShares']


def export(scan_date, output):
    report = json.loads((ROOT / 'scans' / scan_date / 'full' / 'results.json').read_text(encoding='utf-8'))
    if report['scanDate'] != scan_date:
        raise ValueError('Scan date mismatch')
    rows = []
    for record in report['records']:
        for side in ([record, {**record, **record['short']}] if 'short' in record else [record]):
            if side['classification'] != 'match':
                continue
            if side['dataDate'] != scan_date or any(side.get(k) is None for k in FIELDS if k not in ('channelUpper', 'channelLower')):
                raise ValueError(f'Incomplete candidate: {side.get("symbol")}')
            rows.append({k: side[k] for k in FIELDS})
    rows.sort(key=lambda x: (x['direction'], x['group'], x['symbol']))
    errors = sum(r['classification'] == 'error' for r in report['records'])
    data = {'schemaVersion': 1, 'scanDate': scan_date,
            'completedAtEastern': report['completedAtEastern'],
            'coverageWarning': report.get('coverageWarning', ''),
            'coverage': {'planned': report['planned'], 'checked': len(report['records']),
                         'valid': len(report['records']) - errors, 'errors': errors,
                         'partial': bool(report.get('partial') or errors)},
            'universe': {k: {f: v[f] for f in ['asOf', 'source', 'basis']} | {'count': len(v['members'])}
                         for k, v in report['universe'].items()},
            'counts': {f'{direction}:{market}': sum(r['direction'] == direction and r['group'] == market for r in rows)
                       for direction in ['long', 'short'] for market in ['SP500', 'TSX60']},
            'sizingAssumptions': report.get('sizingParameters', {}),
            'rules': 'Weekly MACD(12,26,9) slope; FI EMA(2); pending trailing entry; long close < EMA13, short close > EMA13; tick .01; swing 10 days; Wilder ATR14 x2; profit target = Elder AutoEnvelope opposite band (EMA22, 100-day deviation stdev x2.7, weekly reset; long upper band, short lower band), fallback entry +/- 2xATR14 when band is not beyond entry; targetPct vs last close.',
            'notice': 'Independent hypothetical sizing; two stop alternatives; excludes costs/slippage/borrow fees. No orders. Partial coverage is not zero matches. Weekly signals may change.',
            'candidates': rows}
    folder = output / scan_date
    folder.mkdir(parents=True, exist_ok=True)
    (folder / 'candidates.json').write_text(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + '\n', encoding='utf-8')
    with (folder / 'candidates.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    lines = [f'# Daily candidates {scan_date}', '', f'Valid {data["coverage"]["valid"]}; errors {errors}.', '',
             '|Direction|Market|Symbol|Company|Currency|Entry|Target|Target % vs close|Target method|Swing stop|swingShares|ATR stop|atrShares|',
             '|---|---|---|---|---|---:|---:|---:|---|---:|---:|---:|---:|']
    for r in rows:
        name = r['name'].replace('|', '/').replace('\n', ' ')
        lines.append(f'|{r["direction"]}|{r["group"]}|{r["symbol"]}|{name}|{r["currency"]}|{r["entry"]:.2f}|{r["target"]:.2f}|{r["targetPct"]:+.2f}%|{r["targetMethod"]}|{r["swingStop"]:.2f}|{r["swingShares"]}|{r["atrStop"]:.2f}|{r["atrShares"]}|')
    (folder / 'candidates.md').write_text('\n'.join(lines) + '\n', encoding='utf-8')
    dates = sorted(p.name for p in output.iterdir() if p.is_dir() and (p / 'candidates.json').exists())
    (output / 'index.json').write_text(json.dumps({'latest': dates[-1], 'dates': dates}, indent=2) + '\n', encoding='utf-8')
    (output / 'latest.json').write_text((output / dates[-1] / 'candidates.json').read_text(encoding='utf-8'), encoding='utf-8')
    return {'date': scan_date, 'candidates': len(rows), 'output': str(folder)}


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--date', required=True)
    parser.add_argument('--output', type=Path, default=ROOT / 'public-candidates')
    args = parser.parse_args()
    print(json.dumps(export(args.date, args.output), ensure_ascii=True))
