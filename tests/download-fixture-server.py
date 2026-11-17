"""Development-only local HTTP fixtures for channels.download tests.
Run under the root-controlled test session, not shipped as an app runtime.
Uses a 32-byte Tencent-oracle keystream fixture, never real media parameters.
"""
import argparse
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import time
from urllib.parse import urlsplit

KEYSTREAM = bytes.fromhex('e19ed5d2ca98af2da7a18d07cab39b52a0ab0232d180af1472b36dcf1af5e46f')
PREFIX = bytes.fromhex('000000186674797069736f6d0000000069736f6d6d703432') + b'12345678'
TAIL = bytes(range(256)) * 256 + b'unchanged-tail\x00\xff'
CLEAR = PREFIX + TAIL
CIPHER = bytes(a ^ b for a, b in zip(PREFIX, KEYSTREAM)) + TAIL
QUERY = 'sig=A%2fb+%2F&token=x%3Dy%26z&&empty=&X-snsvideoflag=xWT111'

class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, fmt, *args):
        pass
    def do_GET(self):
        parsed = urlsplit(self.path)
        name = parsed.path.strip('/')
        if name == 'quality' and parsed.query != QUERY:
            self.send_response(400)
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        if name == 'redirect':
            self.send_response(302)
            self.send_header('Location', '/ok')
            self.send_header('Content-Length', '0')
            self.end_headers()
            return
        body = CLEAR if name == 'clear' else CIPHER
        if name == 'short':
            body = CIPHER[:8]
        if name == 'cancel':
            body += TAIL * 4
        self.send_response(206 if name == 'partial' else 200)
        self.send_header('Content-Type', 'video/mp4')
        self.send_header('X-enclen', '4194305' if name == 'invalid-enclen' else '32')
        if name == 'bad-encoding':
            self.send_header('Content-Encoding', 'gzip')
        if name == 'chunked':
            self.send_header('Transfer-Encoding', 'chunked')
        else:
            self.send_header('Content-Length', str(len(body) + (33 if name == 'truncated' else 0)))
        if name == 'partial':
            self.send_header('Content-Range', f'bytes 0-{len(body)-1}/{len(body)}')
        self.send_header('Connection', 'close')
        self.end_headers()
        try:
            for start in range(0, len(body), 4096):
                chunk = body[start:start + 4096]
                if name == 'chunked':
                    self.wfile.write(f'{len(chunk):x}\r\n'.encode() + chunk + b'\r\n')
                else:
                    self.wfile.write(chunk)
                self.wfile.flush()
                if name == 'cancel':
                    time.sleep(0.02)
            if name == 'chunked':
                self.wfile.write(b'0\r\n\r\n')
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--port', type=int, default=18763)
    args = parser.parse_args()
    server = ThreadingHTTPServer(('127.0.0.1', args.port), Handler)
    print(json.dumps({'baseUrl': f'http://127.0.0.1:{server.server_port}', 'fixtureBytes':len(CLEAR), 'decodeKey':'1', 'encLen':32}), flush=True)
    server.serve_forever()
