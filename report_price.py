"""Persist daily report snapshots without rewriting legacy published values."""
from decimal import Decimal, ROUND_HALF_UP
import math

def valid(x):
    return isinstance(x,(int,float)) and math.isfinite(x)

def save_report_prices(payload, now):
    for day, rec in payload['records'].items():
        old=rec.get('reportPrice') or {}
        if old.get('locked'): continue
        avg=rec.get('smmAvg'); fx=rec.get('reportFx') or {}
        rate=fx.get('rate',rec.get('fx')); tax=rec.get('tax',0.13)
        legacy=day<'2026-12-01'
        if not valid(avg): continue
        if legacy and valid(rec.get('smmUsd')):
            value=rec['smmUsd']; state='legacy'; locked=True
        elif valid(rate) and 3<rate<15 and valid(tax) and 0<=tax<=1:
            value=int((Decimal(str(avg))*100/Decimal(str(rate))/(1+Decimal(str(tax)))).quantize(Decimal('1'),rounding=ROUND_HALF_UP))
            locked=legacy or bool(fx.get('locked')); state='legacy_calculated' if legacy else ('locked' if locked else ('provisional' if fx else 'fallback'))
        else: continue
        snap={'avg':avg,'rate':rate,'tax':tax,'usd':value,'locked':locked,'state':state,'quote_at':fx.get('quote_at'),'source':fx.get('source') or rec.get('sources',{}).get('fx')}
        if all(old.get(k)==v for k,v in snap.items()): continue
        snap['saved_at']=now.isoformat(timespec='seconds')
        rec['reportPrice']=snap
        rec.setdefault('reportPriceHistory',[]).append(dict(snap))
