"""Parse only the public, dated China NPI 10-12% quote."""
import re
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

URL = 'https://www-old.metal.com/Nickel/202412310017'
N = r'([\d,]+(?:\.\d+)?)'

def parse_metal(text, today):
    s = ' '.join(text.split())
    if not re.search(r'China NPI 10-12% Price', s, re.I) or 'Ex-works, China' not in s or 'VAT included' not in s:
        raise ValueError('Wrong NPI specification')
    m = re.search(r'VAT excluded\s+'+N+r'\s+USD/nickel unit', s)
    a = re.search(r'Original\s+'+N+r'\s+yuan/nickel unit', s)
    r = re.search(r'Price Range:\s*'+N+r'\s*[-–~]\s*'+N, s)
    d = re.search(r'\b([A-Z][a-z]{2})\s+(\d{1,2}),\s*(\d{4})\s+Update Time:', s)
    if not all((m,a,r,d)):
        raise ValueError('Missing public quote fields')
    month = 'Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec'.split().index(d[1])+1
    key = date(int(d[3]),month,int(d[2])).isoformat()
    if key > today:
        raise ValueError('Future quote date')
    dec = lambda x: Decimal(x.replace(',',''))
    usd, avg, lo, hi = map(dec,(m[1],a[1],r[1],r[2]))
    if not (0 < lo <= usd <= hi and 100 < avg < 5000 and abs((lo+hi)/2-usd) <= Decimal('.02')):
        raise ValueError('Unexpected quote range or currency basis')
    low, high = [int((x*avg/usd).quantize(Decimal('1'),rounding=ROUND_HALF_UP)) for x in (lo,hi)]
    if not low <= avg <= high or abs((Decimal(low)+high)/2-avg)>Decimal('.5'):
        raise ValueError('Reconstructed range inconsistent with original average')
    return key, dict(low=low,high=high,smmAvg=float(avg),tax=.13,smmRangeEstimated=True,smmUsdRange=[float(lo),float(hi)],smmUsdExVat=float(usd))
