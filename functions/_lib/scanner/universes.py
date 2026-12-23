"""Index-universe proxies from the official SPY/XIU daily equity holdings."""
import csv
import io
import re
from datetime import datetime,date
from urllib.request import Request,urlopen
import openpyxl

SPY_URL='https://www.ssga.com/library-content/products/fund-data/etfs/us/holdings-daily-us-en-spy.xlsx'
XIU_PAGE='https://www.blackrock.com/ca/investors/en/products/239832/ishares-sptsx-60-index-etf'
XIU_URL=XIU_PAGE+'/1464253357814.ajax?fileType=csv&fileName=XIU_holdings&dataType=fund'

def _get(url):
    with urlopen(Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=25) as response:
        return response.read()

def parse_spy_rows(rows):
    stamp=None;start=None
    for i,row in enumerate(rows):
        if row and row[0]=='Holdings:':stamp=datetime.strptime(str(row[1]).removeprefix('As of '),'%d-%b-%Y').date().isoformat()
        if row and row[0]=='Name' and 'Ticker' in row:start=i;break
    if stamp is None or start is None:raise ValueError('SPY持仓文件缺少日期或标题')
    headers=list(rows[start]);members=[];seen=set()
    for row in rows[start+1:]:
        data=dict(zip(headers,row));ticker=data.get('Ticker');weight=data.get('Weight')
        if (not isinstance(ticker,str) or not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,19}',ticker)
                or not isinstance(weight,(int,float)) or weight<=0 or data.get('Local Currency')!='USD'):continue
        symbol=ticker.replace('.','-')
        if symbol in seen:raise ValueError('SPY持仓含重复代码')
        seen.add(symbol);members.append({'symbol':symbol,'name':data.get('Name') or symbol,'sector':data.get('Sector') or '', 'group':'SP500'})
    return {'asOf':stamp,'members':members,'source':SPY_URL,'basis':'SPY官方公开股票持仓，作为标普500股票池代理'}

def parse_xiu_csv(text):
    rows=list(csv.reader(io.StringIO(text)));stamp=None;start=None
    for i,row in enumerate(rows):
        if row and row[0]=='Fund Holdings as of':stamp=datetime.strptime(row[1],'%b %d, %Y').date().isoformat()
        if row and row[0]=='Ticker' and 'Asset Class' in row:start=i;break
    if stamp is None or start is None:raise ValueError('XIU持仓文件缺少日期或标题')
    headers=rows[start];members=[];seen=set()
    for row in rows[start+1:]:
        data=dict(zip(headers,row));ticker=data.get('Ticker','')
        if data.get('Asset Class')!='Equity' or not re.fullmatch(r'[A-Z][A-Z0-9.-]{0,19}',ticker):continue
        try:price=float(data.get('Price','0').replace(',',''))
        except ValueError:continue
        if price<=0 or data.get('Exchange')!='Toronto Stock Exchange':continue
        symbol=ticker.replace('.','-')+'.TO'
        if symbol in seen:raise ValueError('XIU持仓含重复代码')
        seen.add(symbol);members.append({'symbol':symbol,'name':data.get('Name') or symbol,'sector':data.get('Sector') or '', 'group':'TSX60'})
    return {'asOf':stamp,'members':members,'source':XIU_URL,'basis':'XIU官方公开股票持仓，作为TSX60股票池代理'}

def validate_universe(universe,scan_date):
    expected={'SP500':(490,520),'TSX60':(60,60)}
    for group,(minimum,maximum) in expected.items():
        data=universe[group];count=len(data['members']);age=(scan_date-date.fromisoformat(data['asOf'])).days
        if count<minimum or count>maximum:raise ValueError(f'{group}名单数量异常：{count}，暂停完整扫描')
        if not 0<=age<=14:raise ValueError(f'{group}持仓日期{data["asOf"]}过旧或晚于扫描日期')

def load_universe(scan_date):
    workbook=openpyxl.load_workbook(io.BytesIO(_get(SPY_URL)),read_only=True,data_only=True)
    try:spy=parse_spy_rows(list(workbook.active.values))
    finally:workbook.close()
    try:csv_text=_get(XIU_URL).decode('utf-8-sig')
    except Exception:
        page=_get(XIU_PAGE).decode('utf-8')
        match=re.search(r'href="([^\"]+fileType=csv[^\"]+dataType=fund[^\"]*)"',page)
        if not match:raise ValueError('无法找到XIU官方持仓下载链接')
        url='https://www.blackrock.com'+match.group(1).replace('&amp;','&')
        csv_text=_get(url).decode('utf-8-sig')
    result={'SP500':spy,'TSX60':parse_xiu_csv(csv_text)}
    validate_universe(result,scan_date)
    return result
