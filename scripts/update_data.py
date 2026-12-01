"""Update public nickel data. Includes public Metal.com NPI quote."""
import asyncio, json, re, sys, calendar
from datetime import datetime, date
from pathlib import Path
from zoneinfo import ZoneInfo
from playwright.async_api import async_playwright
from metal_parser import parse_metal, URL
from fx_parser import parse_rows, URLS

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

async def main():
    now = datetime.now(TZ)
    path = ROOT/'data/prices.json'
    payload = json.loads(path.read_text(encoding='utf-8'))
    records = payload['records']
    status = {}
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(locale='zh-TW', timezone_id='Asia/Taipei')
        page = await context.new_page()
        tachen = {}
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
            status['lme'] = {'ok': True, 'latest_date': max(tachen), 'source': 'Ta Chen'}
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
            if not status['lme']['ok']:
                status['lme']['fallback_error'] = status['lme'].pop('error')
                status['lme'].update(ok=True, latest_date=max(fallback), source='Westmetall fallback')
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
            status['inventory'] = {'ok': True, 'latest_date': key, 'source': 'Anue'}
        except Exception as e:
            if status['inventory']['ok']:
                status['inventory']['primary_error'] = str(e)[:220]
            else:
                status['inventory']['primary_error'] = str(e)[:220]
        try:
            errors = []
            for fxurl in URLS:
                try:
                    await page.goto(fxurl, wait_until='domcontentloaded', timeout=20000)
                    for attempt in range(5):
                        try:
                            captured = datetime.now(TZ)
                            rate, clock, key, basis, raw = parse_rows(await table_rows(page), captured)
                            break
                        except ValueError:
                            if attempt == 4: raise
                            await asyncio.sleep(2)
                    break
                except Exception as e:
                    errors.append(f'{fxurl}: {e}')
            else:
                raise ValueError(' | '.join(errors))
            fx = {'rate': rate, 'date': key, 'source_time': clock,
                  'captured_at': captured.isoformat(timespec='seconds'),
                  'source': fxurl, 'date_basis': basis, 'raw_row': raw}
            payload['latest_fx'] = fx
            observations = payload.setdefault('fx_history', {})
            first = observations.setdefault(key, fx)
            rec = records.setdefault(key, {})
            if rec.get('fx') is None and basis == 'explicit source date':
                rec['fx'] = first['rate']
                rec['fxCapturedAt'] = first['captured_at']
                rec.setdefault('sources', {})['fx'] = first['source']
            status['fx'] = {'ok': basis == 'explicit source date', 'latest_date': key, 'source': fxurl, 'source_time': clock, 'rate': rate, 'raw_row': raw, 'date_basis': basis, 'attempt_errors': errors}
            if not status['fx']['ok']:
                status['fx']['error'] = 'Rate captured but source date unverified; use manual FX for selected date' 
        except Exception as e:
            status['fx'] = {'ok': False, 'error': str(e)[:2000]}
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
    payload['updated_at'] = now.isoformat(timespec='seconds')
    payload['status'] = status
    temp = path.with_suffix('.tmp')
    temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    temp.replace(path)
    print(json.dumps(status, ensure_ascii=False, indent=2))
    # Partial failures remain visible on site. Workflow persists status before failing.
    return 0 if all(s['ok'] for s in status.values()) else 1

if __name__ == '__main__':
    sys.exit(asyncio.run(main()))
