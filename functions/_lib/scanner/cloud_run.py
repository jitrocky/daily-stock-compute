"""Closed-session scan and allowlisted static export. No holdings or broker access."""
import argparse
import hashlib
import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import exchange_calendars as calendars
import scanner
import universes
from export_candidates import export

SITE = Path(__file__).resolve().parents[3]


def session_plan(requested=None, now=None):
    now = now or datetime.now(timezone.utc)
    local = now.astimezone(ZoneInfo('America/Toronto'))
    # Delayed evening job after midnight refers to the just-ended local day.
    target = datetime.fromisoformat(requested).date() if requested else local.date() - timedelta(days=local.hour < 6)
    if not requested:
        # A job delayed past the next morning (GitHub schedule lag) must still
        # scan the last closed session, not fail on today's unclosed session.
        while any(
            calendars.get_calendar(name).is_session(target.isoformat())
            and calendars.get_calendar(name).session_close(target.isoformat()).to_pydatetime() > now
            for name in ('XNYS', 'XTSE')
        ):
            target -= timedelta(days=1)
    groups = []
    for group, name in [('SP500', 'XNYS'), ('TSX60', 'XTSE')]:
        cal = calendars.get_calendar(name)
        if cal.is_session(target.isoformat()):
            if cal.session_close(target.isoformat()).to_pydatetime() > now:
                raise ValueError(f'{target} {name} session has not closed')
            groups.append(group)
    return target.isoformat(), groups


def rebuild_archive():
    data = SITE / 'data'
    archive = {p.parent.name: json.loads(p.read_text(encoding='utf-8'))
               for p in sorted(data.glob('????-??-??/candidates.json'))}
    latest = max(archive)
    (data / 'latest.json').write_text(json.dumps(archive[latest], ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    (data / 'index.json').write_text(json.dumps({'latest': latest, 'dates': sorted(archive)}, indent=2) + '\n', encoding='utf-8')
    payload = json.dumps(archive, ensure_ascii=False, allow_nan=False).replace('<', '\\u003c')
    (SITE / 'archive.js').write_text('window.SCAN_ARCHIVE = ' + payload + ';\n', encoding='utf-8')
    digest = hashlib.sha256((SITE / 'archive.js').read_bytes()).hexdigest()[:12]
    page = SITE / 'index.html'
    if page.exists():
        page.write_text(re.sub(r'archive\.js(?:\?[^"\s]*)?', 'archive.js?v=' + digest, page.read_text(encoding='utf-8')), encoding='utf-8')


def run(requested=None):
    day, groups = session_plan(requested)
    if not groups:
        print(f'{day}: both exchanges closed; no scan or publication')
        return
    if os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
            out.write(f'date={day}\n')
    folder = scanner.ROOT / 'scans' / day / 'full'
    folder.mkdir(parents=True, exist_ok=True)
    original_get = universes._get
    def snapshot_get(url):
        content = original_get(url)
        suffix = '.xlsx' if 'xlsx' in url else '.csv' if 'fileType=csv' in url else '.html'
        (folder / ('official-' + hashlib.sha256(url.encode()).hexdigest()[:12] + suffix)).write_bytes(content)
        return content
    universes._get = snapshot_get
    original_load = scanner.load_universe
    scanner.load_universe = lambda target: {k: v for k, v in original_load(target).items() if k in groups}
    # run_scan accepts one-market sessions while keeping original universe checks.
    if len(groups) == 1:
        # Its member order is fixed; provide an empty validated closed-market group.
        def load_one(target):
            result = original_load(target)
            for group in result:
                if group not in groups:
                    result[group] = {**result[group], 'members': []}
            return result
        scanner.load_universe = load_one
    report = scanner.run_scan(day, workers=10)
    if len(groups) == 1:
        report['coverageWarning'] = 'Closed market excluded: ' + ', '.join(set(['SP500','TSX60']) - set(groups))
        scanner.write_reports(report, folder)
    valid = [r for r in report['records'] if r['classification'] != 'error']
    from collections import Counter
    errors = Counter((r.get('error') or '')[:120] for r in report['records']
                     if r['classification'] == 'error')
    print(f"coverage valid {len(valid)}/{len(report['records'])}; "
          f"top errors: {errors.most_common(5)}", flush=True)
    if not valid or len(valid) < len(report['records']) * .5:
        raise ValueError('Insufficient valid coverage; retained audit, publication stopped')
    if any(r.get('dataDate') != day for r in valid):
        raise ValueError('Quote date mismatch')
    prior_file = SITE / 'data' / day / 'candidates.json'
    if prior_file.exists():
        prior = json.loads(prior_file.read_text(encoding='utf-8'))
        if prior['coverage']['valid'] > len(valid):
            raise ValueError('New scan has worse coverage than delivered same-day scan; retained prior publication')
    result = export(day, SITE / 'data')
    rebuild_archive()
    summary = f'{day}: scan complete; results delivered to private site.\n'
    print(summary)
    if os.getenv('GITHUB_STEP_SUMMARY'):
        with open(os.environ['GITHUB_STEP_SUMMARY'], 'a') as out:
            out.write(summary)
    if os.getenv('GITHUB_OUTPUT'):
        with open(os.environ['GITHUB_OUTPUT'], 'a') as out:
            out.write('publish=true\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--date')
    args = parser.parse_args()
    run(args.date)
