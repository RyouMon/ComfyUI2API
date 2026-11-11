"""Loopback-only, read-only server for the reviewed API documentation files."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
FILES = {
    '/': ('index.html', 'text/html; charset=utf-8'),
    '/index.html': ('index.html', 'text/html; charset=utf-8'),
    '/openapi.json': ('openapi.json', 'application/json; charset=utf-8'),
    '/toonflow-compatibility.html': ('toonflow-compatibility.html', 'text/html; charset=utf-8'),
    '/vendor/swagger-ui-bundle.js': ('vendor/swagger-ui-bundle.js', 'application/javascript'),
    '/vendor/swagger-ui.css': ('vendor/swagger-ui.css', 'text/css'),
}
class Handler(BaseHTTPRequestHandler):
    def serve(self, head=False):
        item = FILES.get(urlsplit(self.path).path)
        if item is None:
            self.send_error(404)
            return
        body = (ROOT / item[0]).read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', item[1])
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.end_headers()
        if not head: self.wfile.write(body)
    def do_GET(self): self.serve()
    def do_HEAD(self): self.serve(True)

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=19141)
    args = parser.parse_args()
    ThreadingHTTPServer(('127.0.0.1', args.port), Handler).serve_forever()
