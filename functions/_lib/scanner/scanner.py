"""One-shot index-universe scan; no web server or broker connection required."""
import argparse
import csv
import gzip
import json
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor,as_completed
from datetime import date,datetime,timezone
from pathlib import Path
from server import fetch_quotes,eastern,validate_symbol
from universes import load_universe
import history_source

ROOT=Path(__file__).resolve().parent

def validate_scan_quote(data,scan_date):
    if data.get('dataStatus')!='complete':raise ValueError(data.get('dataWarning') or '行情数据不完整')
    bars=[b for b in data.get('bars',[]) if b['date']<=scan_date]
    if not bars or bars[-1]['date']!=scan_date:
        raise ValueError(f'数据未齐：要求{scan_date}，实际截至{bars[-1]["date"] if bars else "无日线"}')
    return bars

def _quote(member,scan_date,history=None):
    cached=(history or {}).get(member['symbol'])
    if cached is not None:
        try:
            data=dict(cached);data['bars']=validate_scan_quote(data,scan_date)
            data['scanDate']=scan_date
            return data,None
        except Exception:
            pass
    error=None
    for attempt,delay in enumerate([0,5,20]):
        if delay:time.sleep(delay)
        try:
            data=fetch_quotes(member['symbol']);data['bars']=validate_scan_quote(data,scan_date)
            data['scanDate']=scan_date
            return data,None
        except Exception as exc:error=exc
    return None,str(error)

def write_reports(report,folder):
    folder.mkdir(parents=True,exist_ok=True)
    (folder/'results.json').write_text(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8')
    rows=[side for r in report['records'] for side in
          ([r, {**r, **r['short']}] if 'short' in r else [r])]
    columns=['direction','group','symbol','name','currency','classification','dataDate','quoteSource','lastClose','priceEma13','entry','target','targetPct','targetMethod','channelUpper','channelLower','swingStop','swingShares','atrStop','atrShares','swingDistance','atrDistance','atr','force','weeklyNow','weeklyPrev','weekDate','weeklyIsDeveloping','avg20Turnover','status','error']
    with (folder/'results.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=columns,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    counts=Counter(r['classification'] for r in report['records'])
    shorts=Counter(r['short']['classification'] for r in report['records'] if 'short' in r)
    lines=[f'# 美加三重滤网扫描 · {report["scanDate"]}',
           f'完成时间（多伦多）：{report["completedAtEastern"]}',
           f'范围：{"测试子集，不能视为完整指数扫描" if report["partial"] else "标普500＋TSX60（官方指数ETF股票持仓代理）"}',
           f'计划 {report["planned"]} 只；本次检查 {len(report["records"])} 只；做多匹配 {counts["match"]}；卖空匹配 {shorts["match"]}；历史触及 {counts["observed"]}；此前挂单观察 {counts["active-watch"]}；数据/计算失败 {counts["error"]}。',
           '规则：做多；本周形成中周线MACD(12,26,9)上升、当日Force Index EMA(2)<0、跟踪Buy Stop未被历史日线触及。触发价用于下一交易时段，不代表已成交。',
           '止盈点：Elder AutoEnvelope 通道对侧轨（EMA22、100日偏差标准差×2.7、每周重算；做多上轨、做空下轨），通道不在触发价外侧时用触发价±2×ATR(14) 测算；百分比为距收盘价。止损比较：近10日低点减0.01；Wilder ATR(14)×2。股数按 scan_sizing.json 中各报价币资金参数独立计算，费用／滑点按配置；参数缺失显示待配置。',
           '下表按各市场20日平均成交额降序展示；不是全美加市场扫描。']
    lines.append('卖空规则：形成中周线MACD柱低于上周、日线FI EMA(2)>0、Sell Stop仍待触发。首次触发价为信号日低点减0.01，未触发时只上调。结构止损为近10日高点加0.01，ATR止损为触发价加2倍Wilder ATR(14)。卖空股数按风险预算估算，实际可卖空数量取决于券商保证金和券源，未计借券费用。')
    lines.append('日线价格过滤：做多收盘价须低于EMA(13)，卖空收盘价须高于EMA(13)，等于均线不入选。')
    lines.append('资金参数：'+json.dumps(report.get('sizingParameters',{}),ensure_ascii=False)+'。每只独立测算，不代表可同时建立全部仓位；两个止损方案是替代方案。')
    for group,data in report.get('universe',{}).items():
        lines.append(f'- {group}：{len(data["members"])} 个股票代码，持仓日期 {data["asOf"]}，来源 {data["source"]}')
    header_end=len(lines)
    for category,title in [('match','当日匹配，待下一时段突破'),('observed','当日触及旧挂单，仅为历史观察'),('active-watch','此前挂单仍有效，当日回调条件不满足')]:
        lines+=['',f'## {title}']
        selected=[r for r in rows if r['classification']==category]
        if not selected:lines.append('无。');continue
        lines+=['|方向|市场|代码|名称|币种|收盘|日线EMA(13)|触发价|止盈点|距收盘|结构止损|结构股数|ATR止损|ATR股数|日线截至|行情来源|','|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---|---|']
        for r in sorted(selected,key=lambda r:(r.get('direction','long'),r['group'],-r['avg20Turnover'])):
            name=str(r['name']).replace('|','/').replace('\n',' ')
            price_ema=f'{r["priceEma13"]:.2f}' if r.get('priceEma13') is not None else '—'
            lines.append(f'|{"卖空" if r.get("direction")=="short" else "做多"}|{r["group"]}|{r["symbol"]}|{name}|{r["currency"]}|{r["lastClose"]:.2f}|{price_ema}|{r["entry"]:.2f}|{r.get("target",float("nan")):.2f}|{r.get("targetPct",float("nan")):+.2f}%|{r["swingStop"]:.2f}|{r.get("swingShares") if r.get("swingShares") is not None else "待配置"}|{r["atrStop"]:.2f}|{r.get("atrShares") if r.get("atrShares") is not None else "待配置"}|{r["dataDate"]}|{r.get("quoteSource","")}|')
    lines+=['','## 数据未齐、失败或止损无效']
    failures=[r for r in rows if r['classification'] in ['error','invalid-stops']]
    if not failures:lines.append('无。')
    for r in failures:lines.append(f'- {r["symbol"]} {r.get("direction","")}：{r.get("error") or "止损价格无效，未列为候选"}')
    (folder/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    candidates=sorted([r for r in rows if r['classification']=='match'],key=lambda r:(r.get('direction','long'),r['group'],-r['avg20Turnover']))
    with (folder/'candidates.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=columns,extrasaction='ignore');writer.writeheader();writer.writerows(candidates)
    begin=lines.index('## 当日匹配，待下一时段突破')
    end=next((i for i in range(begin+1,len(lines)) if lines[i].startswith('## ')),len(lines))
    (folder/'candidates.md').write_text('\n'.join([line for line in lines[:header_end] if not line.startswith('计划 ')]+lines[begin:end])+'\n',encoding='utf-8')


def run_scan(scan_date,workers=4,limit=None,symbols=None,sizing_config=None):
    config_path=Path(sizing_config) if sizing_config else ROOT/'scan_sizing.json'
    sizing=json.loads(config_path.read_text(encoding='utf-8')).get('accounts',{}) if config_path.exists() else {}
    target=date.fromisoformat(scan_date)
    if target>eastern(datetime.now(timezone.utc)).date():raise ValueError('扫描日期尚未到来')
    folder=ROOT/'scans'/scan_date/('test' if limit or symbols else 'full')
    folder.mkdir(parents=True,exist_ok=True)
    universe={} if symbols else load_universe(target)
    if symbols:
        members=[{'symbol':validate_symbol(s.strip()),'name':s.strip(),'group':'TSX60' if s.strip().upper().endswith('.TO') else 'SP500'} for s in symbols]
    else:members=[m for group in ['SP500','TSX60'] for m in universe[group]['members']]
    if len({m['symbol'] for m in members})!=len(members):raise ValueError('股票池含重复代码')
    planned=len(members)
    if limit:members=members[:limit]
    (folder/'universe.json').write_text(json.dumps({'retrievedAt':datetime.now(timezone.utc).isoformat(),'universe':universe,'members':members},ensure_ascii=False,indent=2),encoding='utf-8')
    history={} if symbols else history_source.preload(members,scan_date)
    records=[];started=datetime.now(timezone.utc).isoformat()
    process=subprocess.Popen(['node',str(ROOT/'scan_core.mjs')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8',cwd=ROOT)
    try:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures={pool.submit(_quote,m,scan_date,history):m for m in members}
            for future in as_completed(futures):
                member=futures[future];data,error=future.result()
                record={**member,'classification':'error','error':error or ''}
                if data is not None:
                    data['sizing']=sizing.get(data['currency'])
                    payload=json.dumps(data,ensure_ascii=False,allow_nan=False)
                    with gzip.open(folder/(member['symbol']+'.quotes.json.gz'),'wt',encoding='utf-8') as stream:stream.write(payload)
                    process.stdin.write(payload+'\n');process.stdin.flush()
                    response=process.stdout.readline()
                    if not response:raise RuntimeError('扫描指标进程提前退出')
                    evaluated=json.loads(response)
                    if evaluated['ok']:record={**member,**evaluated['result']}
                    else:record['error']=evaluated['error']
                records.append(record)
                with (folder/'progress.jsonl').open('a',encoding='utf-8') as stream:stream.write(json.dumps(record,ensure_ascii=False)+'\n')
                if len(records)%20==0 or len(records)==len(members):print(f'Checked {len(records)}/{len(members)}',flush=True)
    finally:
        process.stdin.close()
        try:process.wait(timeout=10)
        except subprocess.TimeoutExpired:process.kill();process.wait()
        process.stdout.close();process.stderr.close()
    report={'scanDate':scan_date,'startedAt':started,'completedAtEastern':eastern(datetime.now(timezone.utc)).isoformat(),
            'sizingParameters':sizing,'partial':bool(limit or symbols),'planned':planned,'universe':universe,'records':sorted(records,key=lambda r:(r['group'],r['symbol']))}
    write_reports(report,folder)
    print(json.dumps({'records':len(records)},ensure_ascii=True),flush=True)
    return report

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--date',required=True);parser.add_argument('--workers',type=int,choices=range(1,7),default=4)
    parser.add_argument('--sizing-config');parser.add_argument('--limit',type=int);parser.add_argument('--symbols')
    args=parser.parse_args()
    try:
        if args.limit is not None and args.limit<1:raise ValueError('limit必须为正整数')
        run_scan(args.date,args.workers,args.limit,args.symbols.split(',') if args.symbols else None,args.sizing_config)
    except Exception as exc:
        print(json.dumps({'error':str(exc)},ensure_ascii=True),file=sys.stderr);sys.exit(1)
