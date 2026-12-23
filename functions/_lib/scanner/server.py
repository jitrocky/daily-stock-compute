"""Local-only quote proxy and static UI. Python standard library, no API key."""
import argparse
import os
import json
import math
import re
from difflib import SequenceMatcher
from datetime import datetime, timezone, timedelta
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse, quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from markets import MARKET_LIST, MARKETS, market_for_symbol, qualify_symbol, is_us_symbol

ROOT = Path(__file__).resolve().parent

# Small offline bilingual dictionary; wider coverage comes from provider search.
SECURITIES = [
    ('AAPL', 'Apple Inc.', 'NASDAQ', '苹果 苹果公司'),
    ('MSFT', 'Microsoft Corporation', 'NASDAQ', '微软'),
    ('NVDA', 'NVIDIA Corporation', 'NASDAQ', '英伟达 辉达'),
    ('GOOGL', 'Alphabet Inc.', 'NASDAQ', '谷歌 Google'),
    ('AMZN', 'Amazon.com Inc.', 'NASDAQ', '亚马逊'),
    ('META', 'Meta Platforms Inc.', 'NASDAQ', '脸书 Facebook'),
    ('TSLA', 'Tesla Inc.', 'NASDAQ', '特斯拉'),
    ('BRK-B', 'Berkshire Hathaway Inc.', 'NYSE', '伯克希尔 巴菲特'),
    ('RY.TO', 'Royal Bank of Canada', 'TSX', '加拿大皇家银行 加拿大皇银 皇家银行 RBC'),
    ('TD.TO', 'Toronto-Dominion Bank', 'TSX', '道明银行 多伦多道明'),
    ('BMO.TO', 'Bank of Montreal', 'TSX', '蒙特利尔银行 满地可银行'),
    ('BNS.TO', 'Bank of Nova Scotia', 'TSX', '丰业银行'),
    ('CM.TO', 'Canadian Imperial Bank of Commerce', 'TSX', '帝国商业银行 CIBC'),
    ('SHOP.TO', 'Shopify Inc.', 'TSX', '加拿大 Shopify 电商'),
    ('SHOP', 'Shopify Inc.', 'NASDAQ', 'Shopify 电商'),
    ('ENB.TO', 'Enbridge Inc.', 'TSX', '安桥'),
    ('CNR.TO', 'Canadian National Railway Company', 'TSX', '加拿大国家铁路'),
    ('COST', 'Costco Wholesale Corporation', 'NASDAQ', '好市多 开市客'),
    ('SPY', 'SPDR S&P 500 ETF Trust', 'NYSE Arca', '标普500 标普'),
    ('VOO', 'Vanguard S&P 500 ETF', 'NYSE Arca', '先锋 标普500'),
    ('QQQ', 'Invesco QQQ Trust', 'NASDAQ', '纳指 纳斯达克100'),
]
SECURITIES += [
    ('0700.HK','Tencent Holdings Limited','HKEX','腾讯 腾讯控股'),
    ('9988.HK','Alibaba Group Holding Limited','HKEX','阿里巴巴 阿里'),
    ('3690.HK','Meituan','HKEX','美团'),
    ('1810.HK','Xiaomi Corporation','HKEX','小米'),
    ('600519.SS','Kweichow Moutai Co., Ltd.','SSE','贵州茅台 茅台'),
    ('000001.SZ','Ping An Bank Co., Ltd.','SZSE','平安银行'),
    ('300750.SZ','Contemporary Amperex Technology Co., Limited','SZSE','宁德时代'),
    ('2330.TW','Taiwan Semiconductor Manufacturing Company','TWSE','台积电 台積電 TSMC'),
    ('7203.T','Toyota Motor Corporation','Tokyo','丰田 豐田 Toyota'),
    ('6758.T','Sony Group Corporation','Tokyo','索尼 Sony'),
    ('005930.KS','Samsung Electronics Co., Ltd.','KOSPI','三星 Samsung'),
    ('SAP.DE','SAP SE','Xetra','思爱普 SAP'),
    ('ASML.AS','ASML Holding N.V.','Amsterdam','阿斯麦 阿斯麥 ASML'),
    ('MC.PA','LVMH Moet Hennessy Louis Vuitton','Paris','路威酩轩 路易威登 LVMH'),
    ('VOD.L','Vodafone Group Plc','London','沃达丰 Vodafone'),
    ('BHP.AX','BHP Group Limited','ASX','必和必拓 BHP'),
    ('RELIANCE.NS','Reliance Industries Limited','NSE','信实工业 Reliance'),
]

def local_search(query, market_id='AUTO'):
    key = query.strip().casefold()
    if not key:
        return []
    matches = []
    for symbol, name, exchange, aliases in SECURITIES:
        market=market_for_symbol(symbol)
        if market_id!='AUTO' and market['id']!=market_id:continue
        texts = [symbol.casefold(), name.casefold(), aliases.casefold()]
        score = (100 if key == texts[0] else 85 if texts[0].startswith(key)
                 else 75 if any(key in t for t in texts) else
                 55 if len(key) >= 3 and max(SequenceMatcher(None, key, t).ratio() for t in texts[:2]) >= .72 else 0)
        if score:
            matches.append((score, {'symbol': symbol, 'name': name, 'exchange': exchange,'marketId':market['id'],'marketName':market['name']}))
    return [row for _, row in sorted(matches, key=lambda pair: -pair[0])][:10]

def normalize_search(rows, market_id='AUTO'):
    exchanges = {'NMS':'NASDAQ','NGM':'NASDAQ','NCM':'NASDAQ','NAS':'NASDAQ',
                 'NYQ':'NYSE','ASE':'NYSE American','PCX':'NYSE Arca',
                 'BTS':'Cboe','TOR':'TSX','VAN':'TSXV','CNQ':'CSE','NEO':'Cboe Canada'}
    result, seen = [], set()
    for row in rows:
        symbol = row.get('symbol', '')
        market=market_for_symbol(symbol)
        if (row.get('quoteType') not in ['EQUITY', 'ETF']
                or not re.fullmatch(r'[A-Z0-9][A-Z0-9.-]{0,29}', symbol) or symbol in seen
                or (market_id!='AUTO' and market['id']!=market_id)):
            continue
        seen.add(symbol)
        result.append({'symbol':symbol, 'name':row.get('longname') or row.get('shortname') or symbol,
                       'exchange':exchanges.get(row.get('exchange'),row.get('exchDisp') or row.get('exchange') or market['name']),
                       'marketId':market['id'],'marketName':market['name']})
    return result

def search_securities(query, market_id='AUTO'):
    query = query.strip()
    if not query or len(query) > 80:
        raise ValueError('请输入1至80字的公司名称或股票代码')
    if market_id!='AUTO' and market_id not in MARKETS:raise ValueError('未知市场')
    local = local_search(query,market_id)
    qualified=query
    if query.isdigit():
        try:
            qualified=qualify_symbol(query,market_id)
        except ValueError:
            pass
    fallback = False
    try:
        url = ('https://query1.finance.yahoo.com/v1/finance/search?q=' + quote(qualified)
               + '&quotesCount=15&newsCount=0&enableFuzzyQuery=true')
        request = Request(url, headers={'User-Agent':'Mozilla/5.0','Accept':'application/json'})
        with urlopen(request, timeout=6) as response:
            remote = normalize_search(json.load(response).get('quotes', []),market_id)
    except Exception:
        remote, fallback = [], True
    # Online names take priority, exact symbols rank above partial matches.
    merged = {row['symbol']:row for row in local}
    merged.update({row['symbol']:row for row in remote})
    results = sorted(merged.values(), key=lambda row: (row['symbol'].casefold() != query.casefold(),
                     not row['symbol'].casefold().startswith(query.casefold())))[:10]
    return {'results':results,'fallback':fallback,
            'message':'在线搜索暂不可用，仅显示本地常见证券' if fallback else '全球股票 / ETF（行情覆盖以来源为准）'}

def validate_symbol(symbol):
    symbol = symbol.strip().upper()
    if not re.fullmatch(r'[A-Z0-9][A-Z0-9.-]{0,29}', symbol) or symbol.isdigit():
        raise ValueError('股票代码无效；例如 AAPL、0700.HK、600519.SS、7203.T；纯数字代码须选择市场')
    return symbol

def eastern(now):
    try:
        return now.astimezone(ZoneInfo('America/New_York'))
    except ZoneInfoNotFoundError:
        # Windows may not ship the IANA database. US/Canada DST since 2007.
        from datetime import timedelta
        year = now.year
        march = datetime(year, 3, 8, 7, tzinfo=timezone.utc)
        start = march + timedelta(days=(6-march.weekday()) % 7)
        november = datetime(year, 11, 1, 6, tzinfo=timezone.utc)
        end = november + timedelta(days=(6-november.weekday()) % 7)
        offset = -4 if start <= now < end else -5
        return now.astimezone(timezone(timedelta(hours=offset)))

def normalize_chart(chart, symbol, now=None):
    now = now or datetime.now(timezone.utc)
    meta=chart.get('meta',{})
    market=market_for_symbol(symbol)
    zone=meta.get('exchangeTimezoneName') or market['timezone']
    if not zone:raise ValueError('来源未提供交易所时区，无法安全判断收盘；请导入已收盘CSV并选择市场')
    try:
        tz=ZoneInfo(zone)
    except ZoneInfoNotFoundError as exc:
        raise ValueError('缺少交易所时区数据库，请安装 tzdata') from exc
    market['timezone']=zone
    local = now.astimezone(tz)
    today = local.date().isoformat()
    regular=(meta.get('currentTradingPeriod') or {}).get('regular') or {}
    end=regular.get('end')
    if isinstance(end,(int,float)) and datetime.fromtimestamp(end,tz).date()==local.date():
        closed_today=now.timestamp()>=end+15*60
        market['close']=datetime.fromtimestamp(end,tz).strftime('%H:%M')
    elif market['close']:
        hour,minute=map(int,market['close'].split(':'))
        closed_today=local.hour*60+local.minute>=hour*60+minute+15
    else:
        closed_today=False
    q = chart['indicators']['quote'][0]
    bars = []
    rejected = []
    for i, stamp in enumerate(chart.get('timestamp', [])):
        date = datetime.fromtimestamp(stamp,tz).date().isoformat()
        if date > today or (date == today and not closed_today):
            continue
        b = {'date': date}
        for key in ['open', 'high', 'low', 'close', 'volume']:
            values = q.get(key, [])
            b[key] = values[i] if i < len(values) else None
        missing = [k for k in ['open','high','low','close','volume']
                   if not isinstance(b[k], (float, int)) or not math.isfinite(b[k])]
        if missing:
            rejected.append({'date':date, 'fields':missing})
            continue
        if min(b[k] for k in ['open','high','low','close']) <= 0 or b['volume'] < 0:
            rejected.append({'date':date,'fields':['价格或成交量非法']})
            continue
        bars.append(b)
    if not bars:
        raise ValueError('没有可用的已收盘日线，请检查代码或改用 CSV')
    raw_currency=meta.get('currency') or market['currency']
    currency,scale={'GBp':('GBP',.01),'GBX':('GBP',.01),'ZAc':('ZAR',.01),'ILA':('ILS',.01)}.get(raw_currency,(raw_currency,1))
    if not currency or not re.fullmatch(r'[A-Z]{3}',currency):raise ValueError('来源报价币种无法识别，无法安全计算仓位')
    if scale!=1:
        for b in bars:
            for key in ['open','high','low','close']:b[key]*=scale
    unavailable = [r for r in rejected if r['date'] > bars[-1]['date']]
    data_warning = ''
    if unavailable:
        newest = max(unavailable, key=lambda r:r['date'])
        data_warning = (f"数据源 {newest['date']} 的日线不完整，缺失／无效字段：{', '.join(newest['fields'])}。"
                        f"最后有效日线为 {bars[-1]['date']}；请稍后重新获取，当前暂停生成下一交易日计划。")
    market_time = meta.get('regularMarketTime')
    market_date = None
    if not data_warning and isinstance(market_time, (int,float)):
        market_date = datetime.fromtimestamp(market_time,tz).date().isoformat()
        if market_date > bars[-1]['date'] and (market_date < today or closed_today):
            data_warning = (f'数据源最新交易日为 {market_date}，但尚未返回完整日线；'
                            f"最后有效日线为 {bars[-1]['date']}。请稍后重新获取，当前暂停生成下一交易日计划。")
    return {'symbol': symbol, 'currency': currency, 'bars': bars,
            'name': meta.get('longName', meta.get('shortName', symbol)),
            'source': 'Yahoo Finance 日线（非实时）', 'asOf': today,
            'fetchedAt': now.isoformat(), 'fetchedAtEastern':eastern(now).isoformat(),
            'fetchedAtLocal':local.isoformat(),'market':market,'quoteScale':scale,'rawCurrency':raw_currency,
            'dataStatus':'incomplete' if data_warning else 'complete', 'dataWarning':data_warning,
            'expectedThrough':max([bars[-1]['date']]+[r['date'] for r in unavailable]
                                  +([market_date] if market_date and (market_date<today or closed_today) else [])),
            'rejectedBars':rejected,
            'priceBasis': ('使用来源的同口径 OHLC；不混用 Adj Close。请核对拆股与复权。'
                           +(f'原始 {raw_currency} 已将全部价格统一换算为 {currency}（×{scale}）。' if scale!=1 else ''))}

def fetch_yahoo_quotes(symbol):
    symbol = validate_symbol(symbol)
    errors = []
    best = None
    for host in ['query1.finance.yahoo.com', 'query2.finance.yahoo.com']:
        url = f'https://{host}/v8/finance/chart/{quote(symbol)}?range=5y&interval=1d&events=splits'
        try:
            req = Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'})
            with urlopen(req, timeout=10) as response:
                payload = json.load(response)
            result = payload.get('chart', {}).get('result')
            if not result:
                raise ValueError('行情源未返回该股票的日线')
            normalized = normalize_chart(result[0], symbol)
            if normalized['dataStatus'] == 'complete':
                return normalized
            if best is None or normalized['bars'][-1]['date'] > best['bars'][-1]['date']:
                best = normalized
        except Exception as exc:
            errors.append(str(exc))
    if best is not None:
        return best
    raise ValueError('行情获取失败（来源可能限流或代码不存在）；可稍后重试或导入 CSV。' + ' / '.join(errors)[:180])

def is_canadian(symbol):
    return symbol.endswith(('.TO','.V','.NE','.CN'))

def normalize_nasdaq(payload, symbol, now=None):
    symbol = validate_symbol(symbol)
    if not is_us_symbol(symbol):
        raise ValueError('Nasdaq 备用源仅用于美股上市代码，不转换海外交易所证券')
    now = now or datetime.now(timezone.utc)
    local = eastern(now)
    today = local.date().isoformat()
    rows = ((payload.get('data') or {}).get('tradesTable') or {}).get('rows') or []
    if not rows or (payload.get('status') or {}).get('rCode',200) != 200:
        raise ValueError('Nasdaq 未返回可用历史日线')
    bars,seen,rejected=[],set(),[]
    for row in rows:
        try:
            date=datetime.strptime(row['date'],'%m/%d/%Y').date().isoformat()
        except (KeyError,TypeError,ValueError) as exc:
            raise ValueError('Nasdaq 历史日线日期无效，无法确定安全截断位置') from exc
        if date>today or (date==today and (local.hour,local.minute)<(16,15)):
            continue
        if date in seen:raise ValueError('Nasdaq 历史日线日期重复，无法安全计算')
        seen.add(date)
        try:
            b={'date':date}
            for key in ['open','high','low','close','volume']:
                value=float(str(row[key]).replace('$','').replace(',','').strip())
                if not math.isfinite(value):raise ValueError('nonfinite')
                b[key]=value
            if (min(b[k] for k in ['open','high','low','close'])<=0 or b['volume']<0
                    or b['high']<max(b['open'],b['close'],b['low'])
                    or b['low']>min(b['open'],b['close'],b['high'])):
                raise ValueError('invalid OHLCV')
            bars.append(b)
        except (KeyError,TypeError,ValueError):
            rejected.append({'date':date,'fields':['缺失或非法OHLCV']})
    bars.sort(key=lambda b:b['date'])
    if not bars:raise ValueError('Nasdaq 没有可用的已收盘日线')
    cutoff=max((r['date'] for r in rejected),default=None)
    if cutoff and cutoff>=bars[-1]['date']:
        raise ValueError(f'Nasdaq 最新日线 {cutoff} 含缺失或非法字段，无法安全计算')
    if cutoff:bars=[b for b in bars if b['date']>cutoff]
    history_note=f'Nasdaq 历史 {cutoff} 存在异常；仅使用 {bars[0]["date"]} 起的连续有效历史，未补值或拼接来源。' if cutoff else ''
    return {'symbol':symbol,'name':symbol,'currency':'USD','bars':bars,'asOf':today,
            'source':'Nasdaq 历史日线（备用，非实时）','fetchedAt':now.isoformat(),
            'fetchedAtEastern':local.isoformat(),'dataStatus':'complete','dataWarning':'',
            'expectedThrough':bars[-1]['date'],'rejectedBars':rejected,'historyTrimmedThrough':cutoff,'historyNote':history_note,'market':market_for_symbol(symbol),'fetchedAtLocal':local.isoformat(),
            'priceBasis':'整段历史 OHLCV 均来自 Nasdaq，不拼接 Yahoo。按来源原始口径；请核对拆股与复权。'}

def fetch_nasdaq_quotes(symbol):
    symbol=validate_symbol(symbol)
    if not is_us_symbol(symbol):raise ValueError('Nasdaq 备用源仅支持美股')
    now=datetime.now(timezone.utc)
    today=eastern(now).date()
    start=today-timedelta(days=5*366)
    errors=[]
    for asset in ['stocks','etf']:
        url=(f'https://api.nasdaq.com/api/quote/{quote(symbol)}/historical?assetclass={asset}'
             f'&fromdate={start.isoformat()}&todate={today.isoformat()}&limit=5000')
        try:
            request=Request(url,headers={'User-Agent':'Mozilla/5.0','Accept':'application/json',
                                         'Origin':'https://www.nasdaq.com'})
            with urlopen(request,timeout=10) as response:
                payload=json.load(response)
            return normalize_nasdaq(payload,symbol,now)
        except Exception as exc:
            errors.append(str(exc))
    raise ValueError('Nasdaq 备用行情暂不可用：'+' / '.join(errors)[:160])

def fetch_quotes(symbol):
    symbol=validate_symbol(symbol)
    primary=None
    primary_error=''
    try:
        primary=fetch_yahoo_quotes(symbol)
        if primary['dataStatus']=='complete':return primary
    except Exception as exc:
        primary_error=str(exc)
    backup_error=''
    if is_us_symbol(symbol):
        try:
            backup=fetch_nasdaq_quotes(symbol)
            required=(primary or {}).get('expectedThrough')
            if required and backup['bars'][-1]['date']<required:
                backup_error=f"Nasdaq 仅更新至 {backup['bars'][-1]['date']}，尚未覆盖 {required}"
            else:
                backup['fallbackUsed']=True
                backup['fallbackReason']=(primary or {}).get('dataWarning') or primary_error
                backup['name']=(primary or {}).get('name',symbol)
                return backup
        except Exception as exc:
            backup_error=str(exc)
    if primary is not None:
        if backup_error:
            primary['dataWarning']+=' 备用来源：'+backup_error
        return primary
    raise ValueError('行情获取失败：'+primary_error+('；'+backup_error if backup_error else '')+'。可稍后重试或导入 CSV。')

