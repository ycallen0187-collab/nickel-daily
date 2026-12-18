"""Update public nickel data. Includes public Metal.com NPI quote."""
import asyncio, json, re, sys, calendar, argparse
from datetime import timedelta
from datetime import datetime, date
from pathlib import Path
from zoneinfo import ZoneInfo
from playwright.async_api import async_playwright
from metal_parser import parse_metal, URL
from fx_parser import collect_fx

ROOT = Path(__file__).resolve().parents[1]
TZ = ZoneInfo('Asia/Taipei')
MONTHS = {v: i for i, v in enumerate(calendar.month_name) if v}

def num(value):
    value = value.strip().replace(',', '')
    if not re.fullmatch(r'-?\d+(?:\.\d+)?', value):
        raise ValueError('Unexpected numeric cell: ' + value[:40])
    return float(value)

def parse_tachen(rows, year):
    """The visible annual table has six month groups, day/cash/3M per group."""
    result, months = {}, None
    names = list(calendar.month_abbr)
    for cells in rows:
        if len(cells) == 6 and all(c in names[1:] for c in cells):
            months = [names.index(c) for c in cells]
        elif months and len(cells) in (18, 24):
            stride = len(cells) // 6
            for i, month in enumerate(months):
                day, cash, three = cells[i*stride:i*stride+3]
                if not day.isdigit() or not cash or not three:
                    continue
                key = date(year, month, int(day)).isoformat()
                a, b = num(cash), num(three)
                if not 1000 < a < 100000 or not 1000 < b < 100000:
                    raise ValueError('LME price outside expected USD/MT range')
                result[key] = {'cash': a, 'three': b}
    if not result:
        raise ValueError('No annual price rows found in Ta Chen table')
    return result

def parse_westmetall(rows):
    result = {}
    for cells in rows:
        if len(cells) != 4:
            continue
        m = re.fullmatch(r'(\d+)\. (\w+) (\d{4})', cells[0])
        if not m or m[2] not in MONTHS:
            continue
        key = date(int(m[3]), MONTHS[m[2]], int(m[1])).isoformat()
        cash, three, stock = map(num, cells[1:])
        if not (1000 < cash < 100000 and 1000 < three < 100000 and 0 <= stock < 10000000):
            raise ValueError('Unexpected LME values')
        result[key] = {'cash': cash, 'three': three, 'inventory': stock}
    if not result:
        raise ValueError('No dated Westmetall rows')
    return result

async def table_rows(scope):
    return await scope.locator('tr').evaluate_all("rows => rows.map(r => Array.from(r.children).filter(c => c.tagName === 'TD' || c.tagName === 'TH').map(c => c.innerText.trim()))")

def options():
    parser = argparse.ArgumentParser()
    parser.add_argument('--date', default='auto')
    parser.add_argument('--source', choices=['all','lme','inventory','smm','fx'], default='all')
    parser.add_argument('--mode', choices=['missing','refresh'], default='missing')
    args = parser.parse_args()
    today = datetime.now(TZ).date()
    if args.date == 'yesterday': args.date = (today-timedelta(days=1)).isoformat()
    if args.date != 'auto':
        d = date.fromisoformat(args.date)
        if d.isoformat() != args.date or d > today: parser.error('Invalid target date')
    return args

async def main():
    args = options()
    now = datetime.now(TZ)
    path = ROOT/'data/prices.json'
    payload = json.loads(path.read_text(encoding='utf-8'))
    original = payload['records']
    import copy
    records = copy.deepcopy(original)
    original_fx = copy.deepcopy(payload.get('fx_history', {}))
    original_latest = copy.deepcopy(payload.get('latest_fx'))
    status = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(locale='zh-TW', timezone_id='Asia/Taipei')
        page = await context.new_page()
        tachen = {}
        fallback = {}
        anue_date = None
        try:
            await page.goto('https://www.tachen.com/nickel/nickelrpt.asp', wait_until='domcontentloaded', timeout=60000)
            frame = page.frame_locator('frame[name="bottomFrame"]')
            await frame.get_by_text(re.compile('Nickel Cash and 3 Month Prices')).wait_for(timeout=30000)
            tachen = parse_tachen(await table_rows(frame), now.year)
            # Only use dated rows up to today. Historical values retain SMM fields.
            for key, values in tachen.items():
                if key <= now.date().isoformat():
                    rec = records.setdefault(key, {})
                    rec.update(values)
                    rec.setdefault('sources', {})['lme'] = 'https://www.tachen.com/nickel/nickelrpt.asp'
            tachen = {k:v for k,v in tachen.items() if k <= now.date().isoformat()}
            status['lme'] = {'ok': True, 'latest_date': max(tachen), 'source': 'Ta Chen', 'tachen_rows': len(tachen), 'tachen_first': min(tachen), 'tachen_latest': max(tachen)}
        except Exception as e:
            status['lme'] = {'ok': False, 'error': str(e)[:220]}
        # Supplement inventory and provide an explicitly labeled price fallback.
        try:
            await page.goto('https://www.westmetall.com/en/markdaten.php?action=table&field=LME_Ni_cash', wait_until='domcontentloaded', timeout=60000)
            fallback = parse_westmetall(await table_rows(page))
            for key, values in fallback.items():
                if key > now.date().isoformat():
                    continue
                rec = records.setdefault(key, {})
                rec['inventory'] = values['inventory']
                rec.setdefault('sources', {})['inventory'] = 'https://www.westmetall.com/en/markdaten.php?action=table&field=LME_Ni_cash'
                if key not in tachen:
                    rec.update(cash=values['cash'], three=values['three'])
                    rec['sources']['lme'] = rec['sources']['inventory']
            status['inventory'] = {'ok': True, 'latest_date': max(fallback), 'source': 'Westmetall fallback'}
            fallback = {k:v for k,v in fallback.items() if k <= now.date().isoformat()}
            status['lme'].update(westmetall_rows=len(fallback), westmetall_first=min(fallback), westmetall_latest=max(fallback))
            if not status['lme']['ok'] or max(fallback) > status['lme']['latest_date']:
                if 'error' in status['lme']: status['lme']['primary_error'] = status['lme'].pop('error')
                status['lme'].update(ok=True, latest_date=max(fallback), source='Westmetall fallback')
            if args.date != 'auto':
                status['lme']['target_fetched'] = args.date in tachen or args.date in fallback
                status['lme']['target_source'] = 'Ta Chen' if args.date in tachen else ('Westmetall fallback' if args.date in fallback else None)
        except Exception as e:
            status['inventory'] = {'ok': False, 'error': str(e)[:220]}
        try:
            await page.goto('https://invest.cnyes.com/EOD/detail/NDWS', wait_until='domcontentloaded', timeout=60000)
            await page.get_by_text(re.compile(r'計算截至\s*\d{4}/\d{2}/\d{2}')).wait_for(timeout=30000)
            text = await page.locator('body').inner_text()
            day = re.search(r'計算截至\s*(\d{4}/\d{2}/\d{2})', text)
            price = re.search(r'市場收盤\s*\d{1,2}/\d{1,2}\s+\d{2}:\d{2}\s*\(UTC\+8\)\s*([\d,]+\.\d+)', text)
            if not day or not price:
                raise ValueError('Could not identify inventory quote and business date')
            key = date.fromisoformat(day[1].replace('/', '-')).isoformat()
            stock = num(price[1])
            if key > now.date().isoformat() or not 0 <= stock < 10000000:
                raise ValueError('Invalid inventory date or value')
            rec = records.setdefault(key, {})
            rec['inventory'] = stock
            rec.setdefault('sources', {})['inventory'] = 'https://invest.cnyes.com/EOD/detail/NDWS'
            anue_date = key
            status['inventory'] = {'ok': True, 'latest_date': key, 'source': 'Anue'}
        except Exception as e:
            if status['inventory']['ok']:
                status['inventory']['primary_error'] = str(e)[:220]
            else:
                status['inventory']['primary_error'] = str(e)[:220]
        try:
            captured = datetime.now(TZ)
            quotes, errors = await asyncio.to_thread(collect_fx, captured, None if args.date == 'auto' else args.date)
            if not quotes: raise ValueError(' | '.join(errors))
            observations = payload.setdefault('fx_history', {})
            for key, (rate, clock, source, basis, raw) in quotes.items():
                fx = {'rate':rate,'date':key,'source_time':clock,'captured_at':captured.isoformat(timespec='seconds'),'source':source,'date_basis':basis,'raw_row':raw}
                if key not in observations or args.mode == 'refresh': observations[key]=fx
                rec=records.setdefault(key,{})
                if rec.get('fx') is None or args.mode == 'refresh':
                    rec['fx']=rate
                    rec['fxCapturedAt']=fx['captured_at']
                    rec.setdefault('sources',{})['fx']=source
                if key == max(quotes): payload['latest_fx']=fx
            key=max(quotes)
            status['fx']={'ok':True,'latest_date':key,'source':quotes[key][2],'rate':quotes[key][0],'source_time':quotes[key][1],'attempt_errors':errors,'fetched_dates':sorted(quotes)}
        except Exception as e:
            status['fx']={'ok':False,'error':str(e)[:2000]}
        try:
            await page.goto(URL, wait_until='domcontentloaded', timeout=30000)
            await page.get_by_text('Original', exact=True).first.wait_for(timeout=20000)
            key, quote = parse_metal(await page.locator('body').inner_text(), now.date().isoformat())
            rec = records.setdefault(key, {})
            # Preserve existing verified ranges; never replace them with estimates.
            if rec.get('low') is not None and rec.get('high') is not None and not rec.get('smmRangeEstimated'):
                quote.pop('low'); quote.pop('high'); quote.pop('smmRangeEstimated')
            rec.update(quote)
            rec.setdefault('sources', {})['smm'] = URL
            status['smm'] = {'ok': True, 'latest_date': key, 'source': 'Metal.com (CNY average; estimated range)'}
        except Exception as e:
            status['smm'] = {'ok': False, 'error': str(e)[:220]}
        await browser.close()
    groups = {'lme': ['cash','three'], 'inventory': ['inventory'], 'smm': ['low','high','smmAvg','tax','smmRangeEstimated','smmUsdRange','smmUsdExVat'], 'fx': ['fx','fxCapturedAt']}
    selected = list(groups) if args.source == 'all' else [args.source]
    target = None if args.date == 'auto' else args.date
    written = {group: set() for group in selected}
    # Count actual dated LME observations, not calendar days or FX-only rows.
    recent = set(sorted({k for k, v in original.items() if v.get('cash') is not None or v.get('three') is not None} | set(tachen) | set(fallback))[-3:])
    primary_dates = {'lme': set(tachen), 'inventory': {anue_date} if anue_date else set()}
    observed_dates = {'lme': set(tachen) | set(fallback), 'inventory': set(fallback) | primary_dates['inventory']}
    corrections = {g: [] for g in ('lme', 'inventory')}
    for key, candidate in records.items():
        for group in selected:
            # Always retain a newly observed SMM quote on its own business date.
            cross_smm = group == 'smm' and status[group]['ok'] and key == status[group].get('latest_date')
            cross_fx = group == 'fx' and status[group]['ok'] and key == status[group].get('latest_date')
            if target and key != target and not cross_smm and not cross_fx: continue
            if not status[group]['ok']: continue
            old = original.get(key, {})
            changed = False
            if group in primary_dates:
                if key not in observed_dates[group]: continue
                primary = key in primary_dates[group]
                source = candidate.get('sources', {}).get(group)
                previous_source = old.get('sources', {}).get(group)
                fields = groups[group]
                # Never mix the two LME prices from different sources.
                if not all(candidate.get(f) is not None for f in fields): continue
                complete = all(old.get(f) is not None for f in fields)
                allow = not complete or (primary and (key in recent or args.mode == 'refresh')) or (args.mode == 'refresh' and not primary and previous_source and 'westmetall.com' in previous_source)
                if not primary and previous_source and 'westmetall.com' not in previous_source: continue
                if not allow: continue
                values_changed = any(old.get(f) != candidate[f] for f in fields)
                if not values_changed and previous_source == source: continue
                if complete and values_changed:
                    event = {'date': key, 'group': group, 'before': {f: old.get(f) for f in fields}, 'after': {f: candidate[f] for f in fields}, 'previous_source': previous_source, 'source': source, 'at': now.isoformat(timespec='seconds')}
                    payload.setdefault('price_corrections', []).append(event)
                    corrections[group].append(event)
                dest = original.setdefault(key, {})
                dest.update({f: candidate[f] for f in fields})
                dest.setdefault('sources', {})[group] = source
                written[group].add(key)
                continue
            for field in groups[group]:
                if candidate.get(field) is None: continue
                if args.mode == 'missing' and old.get(field) is not None: continue
                if candidate.get(field) == old.get(field): continue
                # Range metadata must follow the actual range, not a retained range.
                if group == 'smm' and field in ('smmRangeEstimated','smmUsdRange','smmUsdExVat') and args.mode == 'missing' and old.get('low') is not None and old.get('high') is not None: continue
                dest = original.setdefault(key, {})
                dest[field] = candidate[field]
                changed = True
                written[group].add(key)
            if changed and candidate.get('sources', {}).get(group):
                original[key].setdefault('sources', {})[group] = candidate['sources'][group]
    if 'fx' not in selected:
        new_fx = payload.get('fx_history', {})
        payload['fx_history'] = original_fx
        if 'fx' in selected and status['fx']['ok']:
            observed = status['fx'].get('latest_date')
            if observed in new_fx: payload['fx_history'][observed] = new_fx[observed]
        if original_latest is None: payload.pop('latest_fx', None)
        else: payload['latest_fx'] = original_latest
    if target:
        required = {'lme':['cash','three'],'inventory':['inventory'],'smm':['low','high','smmAvg'],'fx':['fx']}
        for group in selected:
            missing = [f for f in required[group] if original.get(target, {}).get(f) is None]
            status[group]['target_date'] = target
            status[group]['missing_fields'] = missing
            status[group]['target_complete'] = not missing
    for group in selected:
        status[group]['written_dates'] = sorted(written[group])
        if group in corrections:
            status[group]['recheck_dates'] = sorted(recent)
            status[group]['corrections'] = corrections[group]
    status = {k:v for k,v in status.items() if k in selected}
    if 'fx' in selected:
        try:
            from report_fx import collect_report_fx
            await asyncio.to_thread(collect_report_fx, payload, datetime.now(TZ))
            status['fx']['report_fx_ok'] = True
        except Exception as e:
            status['fx']['report_fx_ok'] = False
            status['fx']['report_fx_error'] = str(e)[:500]
    from report_price import save_report_prices
    save_report_prices(payload, datetime.now(TZ))
    payload['updated_at'] = now.isoformat(timespec='seconds')
    payload['status'] = status
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    temp.replace(path)
    print(json.dumps(status, ensure_ascii=False, indent=2))
    # Partial failures remain visible on site. Workflow persists status before failing.
    return 0 if all(s['ok'] and s.get('target_complete', True) for s in status.values()) else 1

if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
