import re
from datetime import datetime

DETAIL_URL = "https://www.stockq.org/forex/USDCNY.php"
URLS = [DETAIL_URL,'https://www.stockq.org/?view=desktop','https://www.stockq.org/wide.php','https://stockq.org/','https://www.stockq.cn/']

def parse_rows(rows, now):
    candidates = []
    for cells in rows:
        if not cells: continue
        labels = [re.sub(r'\s+', '', c).replace('／','/').upper() for c in cells]
        matches = [i for i, label in enumerate(labels) if label in ('美元/人民幣','美元/人民币','美元兌人民幣','美元兑人民币','USD/CNY','USDCNY')]
        if not matches: continue
        candidates.append(cells)
        offset = matches[0]
        try:
            rate = float(cells[offset+1].replace(',',''))
            if not 3 < rate < 15: continue
            stamp = ' '.join(cells[offset+2:])
            explicit = re.search(r'\b(20\d{2})[-/](\d{1,2})[-/](\d{1,2})\b', stamp)
            clock = re.search(r'(?<!\d)(\d{1,2}:\d{2})(?!\d)', stamp)
            if not clock: continue
            t = datetime.strptime(clock[1], '%H:%M').time()
            if explicit:
                day = datetime(*map(int, explicit.groups())).date()
                basis = 'explicit source date'
            else:
                day = now.date()
                basis = 'capture date inferred from time only; unverified'
                if now.weekday() >= 5 or t > now.time(): continue
            if day > now.date(): continue
            return rate, clock[1], day.isoformat(), basis, cells
        except (ValueError, IndexError):
            continue
    raise ValueError('No usable USD/CNY row; raw candidates: ' + repr(candidates)[:1200])


def parse_detail(body, now):
    # Only accept a quote directly adjacent to the main title and timestamp.
    match = re.search(r'美元\s*[/／]\s*人民[幣币]匯率\s*[:：]?\s*(\d+\.\d+)\s*(?:[+−-]?\d+(?:\.\d+)?\s*%\s*)?台北時間\s*[:：]?\s*((?:20\d{2}[-/])?\d{1,2}[-/]\d{1,2})(?:\s+(\d{1,2}:\d{2}))?', body)
    if not match:
        raise ValueError('Detail page: no unambiguous main quote and date; title area: ' + body[ max(0,body.find('美元/人民幣匯率')):][:500])
    rate = float(match[1])
    if not 3 < rate < 15: raise ValueError('Detail quote out of range')
    parts = list(map(int,re.split('[-/]',match[2])))
    if len(parts)==3:
        day=datetime(*parts).date()
    else:
        day=datetime(now.year,*parts).date()
        if day > now.date(): day=datetime(now.year-1,*parts).date()
        if (now.date()-day).days > 10: raise ValueError('Month/day quote too old to infer year')
    if day > now.date(): raise ValueError('Future FX date')
    return rate, match[3] or '', day.isoformat(), 'explicit source date', [match[0]]

# HTTP transport matches the successful standalone diagnostic.
def collect_fx(now, target=None):
    import urllib.request
    from html.parser import HTMLParser
    import math
    errors = []
    class Text(HTMLParser):
        def __init__(self):
            super().__init__(); self.parts=[]; self.skip=0
        def handle_starttag(self, tag, attrs):
            if tag in ('script','style'): self.skip+=1
        def handle_endtag(self, tag):
            if tag in ('script','style') and self.skip: self.skip-=1
        def handle_data(self, data):
            if not self.skip: self.parts.append(data)
    quotes={}
    for url in (DETAIL_URL,'https://www.stockq.org/','https://www.stockq.org/?utm_source=chatgpt.com'):
        try:
            req=urllib.request.Request(url,headers={'User-Agent':'NickelReportDiagnostic/1.0','Accept':'*/*'})
            with urllib.request.urlopen(req,timeout=25) as r:
                body=r.read().decode(r.headers.get_content_charset() or 'utf-8',errors='replace')
            parser=Text(); parser.feed(body); body=' '.join(parser.parts)
            rate,clock,key,basis,raw=parse_detail(body,now)
            if key != now.date().isoformat(): raise ValueError('Not current Taipei date')
            quotes[key]=(rate,clock,url,basis,raw)
            break
        except Exception as e: errors.append(f'{url}: {e}'[:650])
    if not quotes or (target and target not in quotes):
        try:
            import yfinance as yf
            ticker=yf.Ticker('CNY=X')
            if not quotes:
                bars=ticker.history(period='5d',interval='5m',raise_errors=True)
                for stamp,value in reversed(list(bars.Close.items())):
                    stamp=stamp.tz_convert('Asia/Taipei')
                    if stamp.date()!=now.date() or stamp.to_pydatetime()>now or not math.isfinite(value) or not 3<float(value)<15: continue
                    quotes[stamp.date().isoformat()]=(round(float(value),4),stamp.strftime('%H:%M'),'Yahoo Finance CNY=X (5m)','explicit source date',[str(stamp),float(value)])
                    break
            if target and target not in quotes:
                bars=ticker.history(start=target,end=(datetime.fromisoformat(target)+__import__('datetime').timedelta(days=1)).date().isoformat(),interval='1d',raise_errors=True)
                for stamp,row in bars.iterrows():
                    if stamp.date().isoformat()!=target or target>=now.date().isoformat(): continue
                    value=float(row.Close)
                    if not math.isfinite(value) or not 3<value<15: continue
                    if row.Open==row.High==row.Low==row.Close:
                        errors.append('Yahoo daily '+target+': flat OHLC; not automatically saved'); continue
                    quotes[target]=(round(value,4),'','Yahoo Finance CNY=X (daily)','explicit source date',[str(stamp),float(value)])
        except Exception as e: errors.append('Yahoo Finance: '+str(e)[:500])
    return quotes,errors
