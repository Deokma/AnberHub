"""Single-job private loopback HTTP bridge. No persistent listener/open proxy."""
import http.server, http.client, json, secrets, threading

def run(request,handler):
    token=secrets.token_urlsafe(32);result=[]
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def setup(self):super().setup();self.connection.settimeout(4)
        def do_POST(self):
            if self.path!='/install' or self.headers.get('Authorization')!='Bearer '+token or self.headers.get('Origin') not in (None,'null') or self.headers.get('Host')!=f'127.0.0.1:{self.server.server_port}':self.send_error(403);return
            try:
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=8192:raise ValueError()
                data=json.loads(self.rfile.read(size))
                if data!=request:raise ValueError()
            except (ValueError,OSError):self.send_error(400);return
            # Only the request already selected and approved in native UI is accepted.
            self.send_response(202);self.send_header('Content-Length','0');self.end_headers();self.wfile.flush()
            result.append(data)
    with http.server.HTTPServer(('127.0.0.1',0),Handler) as server:
        server.timeout=5
        def send():
            try:
                c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=5)
                try:c.request('POST','/install',json.dumps(request),{'Authorization':'Bearer '+token,'Content-Type':'application/json'});c.getresponse().read()
                finally:c.close()
            except OSError:pass
        thread=threading.Thread(target=send,daemon=True);thread.start();server.handle_request();thread.join(timeout=5)
    if len(result)!=1:raise ValueError('Local source bridge refused request')
    # All disk and network work is in the main thread (signal cancellation, bounded regex).
    return handler(result[0])
