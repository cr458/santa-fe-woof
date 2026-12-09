# A local stand-in for the site: the page from a folder, /api/data/* from a run mirror (with byte ranges, as Source
# Cooperative and the proxy answer them), /api/alerts from $ALERTS_FILE, /api/run idle, /api/report off,
# anything else under /api a 404 (add a stand-in here for any endpoint you add).
import functools, gzip, http.server, os, re, sys, threading, mimetypes
class H(http.server.SimpleHTTPRequestHandler):
    data = None; ranges = True
    def log_message(self, *a): pass
    def end_headers(self):
        self.send_header('Cache-Control', 'no-store'); super().end_headers()
    def do_GET(self):
        p = self.path.split('?')[0]
        if p == '/api/alerts' and os.environ.get('ALERTS_FILE'):
            b = open(os.environ['ALERTS_FILE'], 'rb').read(); self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b); return
        if p == '/api/run':   # no forecast run in progress, as the live endpoint answers most of the day
            b = b'{"schema":"sfwx.run/v1","ok":true,"running":null,"typical_min":134,"last":{"conclusion":"success"}}'; self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b); return
        if p == '/api/report':
            b = b'{"enabled":false}'; self.send_response(200); self.send_header('Content-Type', 'application/json'); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b); return
        if p.startswith('/api/data/'):
            f = os.path.join(self.data, p[len('/api/data/'):])
            if '..' in p or not os.path.isfile(f): self.send_error(404); return
            size = os.path.getsize(f); rng = self.headers.get('Range'); m = re.match(r'bytes=(\d+)-(\d+)$', rng or '')
            ct = 'application/json' if f.endswith('.json') else 'image/png' if f.endswith('.png') else 'application/octet-stream'
            with open(f, 'rb') as fh:
                if m and self.ranges:
                    a, b = int(m[1]), min(int(m[2]), size - 1); fh.seek(a); body = fh.read(b - a + 1)
                    self.send_response(206); self.send_header('Content-Range', f'bytes {a}-{b}/{size}')
                else:
                    body = fh.read(); self.send_response(200)
            self.send_header('Content-Type', ct)
            if ct == 'application/json' and 'gzip' in (self.headers.get('Accept-Encoding') or ''):
                body = gzip.compress(body, 6); self.send_header('Content-Encoding', 'gzip')
            self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body); return
        if p.startswith('/api/'): self.send_error(404); return
        f = os.path.join(self.directory, p.lstrip('/') or 'index.html')
        if os.path.isdir(f): f = os.path.join(f, 'index.html')
        if '..' in p or not os.path.isfile(f): self.send_error(404); return
        body = open(f, 'rb').read(); ct = mimetypes.guess_type(f)[0] or 'application/octet-stream'
        if f.endswith('.js'): ct = 'text/javascript'
        self.send_response(200); self.send_header('Content-Type', ct)
        if ct.startswith(('text/', 'application/json', 'image/svg')) and 'gzip' in (self.headers.get('Accept-Encoding') or ''):
            body = gzip.compress(body, 6); self.send_header('Content-Encoding', 'gzip')
        self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)
def start(site, data, ranges=True):
    cls = type('HH', (H,), {'data': data, 'ranges': ranges})
    srv = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(cls, directory=site))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f'http://127.0.0.1:{srv.server_address[1]}/'
