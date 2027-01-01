import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from http.server import BaseHTTPRequestHandler
from watchman.server import Watchman

class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try:
            w = Watchman(state_path='/tmp/deadline-watchman-state.json')
            brief = w.run_patrol()
            body = json.dumps(brief, ensure_ascii=False, indent=2).encode()
            code = 200
        except Exception as e:
            body = json.dumps({'error': str(e)}).encode()
            code = 500
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.end_headers()
        self.wfile.write(body)
