"""Stands in front of the S3 test server. Checks AWS Signature V4 the way S3 documents it, then forwards to moto (which runs without auth)."""
import hashlib, hmac, http.client, sys, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, quote
KEY, SECRET = 'STOWTESTKEY', 'stow/test+secret'
def h(k, m): return hmac.new(k, m.encode(), hashlib.sha256).digest()
class P(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *a): pass
    def refuse(self, code, msg):
        b = f'<?xml version="1.0"?><Error><Code>{code}</Code><Message>{msg}</Message></Error>'.encode()
        self.send_response(403); self.send_header('Content-Length', str(len(b))); self.end_headers(); self.wfile.write(b)
    def go(self):
        n = int(self.headers.get('Content-Length') or 0); body = self.rfile.read(n) if n else b''
        path, _, query = self.path.partition('?')
        auth = self.headers.get('Authorization', '')
        if not auth.startswith('AWS4-HMAC-SHA256 '): return self.refuse('AccessDenied', 'Access Denied.')
        f = dict(p.strip().split('=', 1) for p in auth[17:].split(','))
        key, day, region, svc, _ = f['Credential'].split('/')
        if key != KEY: return self.refuse('InvalidAccessKeyId', 'The access key does not exist.')
        q = '&'.join('%s=%s' % (quote(unquote(k), safe='-_.~'), quote(unquote(v), safe='-_.~'))
            for k, v in sorted((p.partition('=')[0], p.partition('=')[2]) for p in query.split('&') if p))
        names = f['SignedHeaders'].split(';')
        heads = ''.join('%s:%s\n' % (k, ' '.join((self.headers.get(k) or '').split())) for k in names)
        payload = self.headers.get('x-amz-content-sha256', '')
        for need in ('host', 'x-amz-date'):
            if need not in names: return self.refuse('AccessDenied', 'unsigned ' + need)
        if payload not in ('UNSIGNED-PAYLOAD',) and not payload.startswith('STREAMING') and payload != hashlib.sha256(body).hexdigest():
            return self.refuse('XAmzContentSHA256Mismatch', 'The provided x-amz-content-sha256 header does not match: ' + payload)
        # S3 signs the URI-encoded key once, and compares against its own encoding of it.
        uri = quote(unquote(path), safe="/-_.~")
        creq = '\n'.join([self.command, uri, q, heads, f['SignedHeaders'], payload])
        sts = '\n'.join(['AWS4-HMAC-SHA256', self.headers['x-amz-date'], f'{day}/{region}/s3/aws4_request', hashlib.sha256(creq.encode()).hexdigest()])
        k = h(h(h(h(('AWS4' + SECRET).encode(), day), region), 's3'), 'aws4_request')
        if not hmac.compare_digest(hmac.new(k, sts.encode(), hashlib.sha256).hexdigest(), f['Signature']):
            print('MISMATCH', self.command, self.path, repr(creq), flush=True)
            return self.refuse('SignatureDoesNotMatch', 'Signature mismatch.')
        c = http.client.HTTPConnection('127.0.0.1', 5556)
        c.request(self.command, self.path, body or None, {k: v for k, v in self.headers.items() if k.lower() not in ('transfer-encoding',)})
        r = c.getresponse(); data = r.read()
        self.send_response(r.status)
        for k, v in r.getheaders():
            if k.lower() not in ('transfer-encoding', 'content-length', 'connection', 'server', 'date'): self.send_header(k, v)
        self.send_header('Content-Length', str(int(r.getheader('Content-Length') or 0) if self.command == 'HEAD' else len(data))); self.end_headers()
        if self.command != 'HEAD': self.wfile.write(data)
        print(self.command, self.path, r.status, flush=True)
    do_GET = do_PUT = do_DELETE = do_HEAD = do_POST = go
if __name__ == '__main__': ThreadingHTTPServer(('127.0.0.1', 5555), P).serve_forever()
