"""Report FX: next calendar day 08:00 Taipei cutoff; preserve legacy reports."""
from datetime import datetime, timedelta, time
from zoneinfo import ZoneInfo
import math
TZ=ZoneInfo('Asia/Taipei')
START='2026-12-01'

def apply_report_fx(payload, now, bars):
    history=payload.setdefault('report_fx_observations', {})
    for stamp, rate in bars:
        if stamp.tzinfo is None or stamp>now or not math.isfinite(rate) or not 3<rate<15: continue
        history[stamp.astimezone(TZ).isoformat()] = round(rate,4)
    for key, rec in payload['records'].items():
        if key<START or rec.get('smmAvg') is None: continue
        cutoff=datetime.combine(datetime.fromisoformat(key).date()+timedelta(days=1),time(8),TZ)
        if now.date()<cutoff.date(): continue
        if rec.get('reportFx',{}).get('locked'): continue
        limit=min(now,cutoff)
        candidates=[(datetime.fromisoformat(t),v) for t,v in history.items() if datetime.fromisoformat(t)<=limit and datetime.fromisoformat(t)>=cutoff-timedelta(days=4)]
        if not candidates: continue
        stamp,rate=max(candidates)
        # Do not freeze an old observation when the feed has not reached cutoff,
        # except on weekends (market may be closed).
        locked=now>=cutoff and (cutoff-stamp<=timedelta(minutes=15) or cutoff.weekday()>=5)
        old=rec.get('reportFx',{})
        if old.get('quote_at') and datetime.fromisoformat(old['quote_at'])>stamp: continue
        rec['reportFx']={'rate':rate,'quote_at':stamp.isoformat(),'cutoff':cutoff.isoformat(),'locked':locked,'source':'Yahoo Finance CNY=X (5m completed close)'}

def collect_report_fx(payload, now):
    import yfinance as yf
    frame=yf.Ticker('CNY=X').history(period='5d',interval='5m',raise_errors=True)
    # A bar labelled 07:55 closes at 08:00; never use the 08:00 bar close (08:05).
    bars=[(stamp.to_pydatetime()+timedelta(minutes=5),float(value)) for stamp,value in frame.Close.items()]
    apply_report_fx(payload,now,bars)
