"""Serve the report on localhost and allow explicit local update requests."""
import json, subprocess, sys, threading, webbrowser, secrets
from datetime import datetime, date
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATE = {'running': False, 'finished_at': None, 'exit_code': None, 'message': ''}
LOCK = threading.Lock()
TOKEN = secrets.token_urlsafe(32)
UPDATE_CMD = [sys.executable, str(ROOT/'scripts/update_data.py')]

def collect(args):
    try:
        p = subprocess.run(UPDATE_CMD + args, cwd=ROOT, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=480)
        (ROOT/'data/local_update.log').write_text(p.stdout+'\n'+p.stderr, encoding='utf-8')
        code = p.returncode
        message = '更新完成' if code == 0 else '部分來源更新失敗，請查看來源狀態；詳細記錄在 data/local_update.log'
    except Exception as e:
        code, message = -1, str(e)
    with LOCK:
        STATE.update(running=False, finished_at=datetime.now().isoformat(timespec='seconds'),
                     exit_code=code, message=message)

class Handler(SimpleHTTPRequestHandler):
    def allowed_host(self):
        return self.headers.get('Host') in ('127.0.0.1:8000', 'localhost:8000')

    def json_response(self, status, value):
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(json.dumps(value, ensure_ascii=False).encode())

    def do_GET(self):
        if not self.allowed_host():
            return self.json_response(403, {'error': 'Local host required'})
        if self.path == '/api/status':
            with LOCK:
                snapshot = dict(STATE, token=TOKEN)
            return self.json_response(200, snapshot)
        return super().do_GET()

    def do_POST(self):
        if not self.allowed_host() or self.headers.get('Origin') not in (
            'http://127.0.0.1:8000', 'http://localhost:8000'):
            return self.json_response(403, {'error': 'Same-origin request required'})
        if self.headers.get('X-Update-Token') != TOKEN:
            return self.json_response(403, {'error': 'Invalid update token'})
        if self.path != '/api/update':
            return self.json_response(404, {'error': 'Not found'})
        try:
            n = int(self.headers.get('Content-Length', '0'))
            if not 0 <= n <= 4096: raise ValueError('Invalid length')
            opts = json.loads(self.rfile.read(n)) if n else {}
            target, source, mode = opts.get('date','auto'), opts.get('source','all'), opts.get('mode','missing')
            if target not in ('auto','yesterday') and date.fromisoformat(target).isoformat() != target: raise ValueError('Invalid date')
            if source not in ('all','lme','inventory','smm','fx') or mode not in ('missing','refresh'): raise ValueError('Invalid options')
        except (ValueError, TypeError, AttributeError):
            return self.json_response(400, {'error': 'Invalid update options'})
        with LOCK:
            if STATE['running']:
                return self.json_response(409, {'error': 'Update already running'})
            STATE.update(running=True, exit_code=None, message='正在上網抓取資料')
        threading.Thread(target=collect, args=(['--date',target,'--source',source,'--mode',mode],), daemon=True).start()
        return self.json_response(202, {'running': True})

if __name__ == '__main__':
    server = ThreadingHTTPServer(('127.0.0.1', 8000), partial(Handler, directory=str(ROOT)))
    print('Open http://127.0.0.1:8000 (keep this window open)', flush=True)
    webbrowser.open('http://127.0.0.1:8000')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
