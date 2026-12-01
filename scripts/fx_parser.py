import re
from datetime import datetime

URLS = ['https://www.stockq.org/?view=desktop','https://www.stockq.org/wide.php','https://stockq.org/','https://www.stockq.cn/']

def parse_rows(rows, now):
    candidates = []
    for cells in rows:
        if not cells or re.sub(r'\s+', '', cells[0]).replace('／','/') not in ('美元/人民幣','美元/人民币'):
            continue
        candidates.append(cells)
        try:
            rate = float(cells[1].replace(',',''))
            if not 3 < rate < 15: continue
            stamp = ' '.join(cells[2:])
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
