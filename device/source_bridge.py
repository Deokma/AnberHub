"""Single-job private loopback HTTP bridge. No persistent listener/open proxy."""
import http.server, http.client, json, secrets, socket, threading, time

BRIDGE_TIMEOUT=5
MAX_CONNECTIONS=8

def run(request,handler):
    token=secrets.token_urlsafe(32);result=[];lock=threading.Lock()
    deadline=time.monotonic()+BRIDGE_TIMEOUT
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def setup(self):
            super().setup()
            self.connection.settimeout(max(.001,min(1,deadline-time.monotonic())))
        def do_POST(self):
            if self.path!='/install' or self.headers.get('Authorization')!='Bearer '+token or self.headers.get('Origin') not in (None,'null') or self.headers.get('Host')!=f'127.0.0.1:{self.server.server_port}':self.send_error(403);return
            try:
                size=int(self.headers.get('Content-Length','0'))
                if not 0<size<=8192:raise ValueError()
                data=json.loads(self.rfile.read(size))
                if data!=request:raise ValueError()
            except (ValueError,OSError):self.send_error(400);return
            # Only the request already selected and approved in native UI is accepted.
            with lock:
                if result or time.monotonic()>=deadline:
                    self.send_error(403);return
                self.send_response(202);self.send_header('Content-Length','0');self.end_headers();self.wfile.flush()
                result.append(data)

    class Server(http.server.ThreadingHTTPServer):
        daemon_threads=True
        request_queue_size=MAX_CONNECTIONS
        def __init__(self,*args):
            self.slots=threading.BoundedSemaphore(MAX_CONNECTIONS)
            self.active=set()
            self.active_lock=threading.Lock()
            super().__init__(*args)
        def handle_error(self,*_):pass
        def process_request(self,request_socket,address):
            # A stalled local client must not block the valid sender. Keep memory bounded.
            if not self.slots.acquire(blocking=False):
                self.shutdown_request(request_socket);return
            with self.active_lock:self.active.add(request_socket)
            try:super().process_request(request_socket,address)
            except BaseException:
                with self.active_lock:self.active.discard(request_socket)
                self.slots.release();raise
        def process_request_thread(self,request_socket,address):
            try:super().process_request_thread(request_socket,address)
            finally:
                with self.active_lock:self.active.discard(request_socket)
                self.slots.release()
        def close_pending(self):
            # Enforce an absolute deadline even for trickling HTTP headers.
            with self.active_lock:pending=list(self.active)
            for conn in pending:
                try:conn.shutdown(socket.SHUT_RDWR)
                except OSError:pass

    with Server(('127.0.0.1',0),Handler) as server:
        def send():
            try:
                c=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=max(.001,deadline-time.monotonic()))
                try:c.request('POST','/install',json.dumps(request),{'Authorization':'Bearer '+token,'Content-Type':'application/json'});c.getresponse().read()
                finally:c.close()
            except OSError:pass
        thread=threading.Thread(target=send,daemon=True);thread.start()
        try:
            while not result:
                remaining=deadline-time.monotonic()
                if remaining<=0:break
                server.timeout=min(.05,remaining);server.handle_request()
        finally:server.close_pending()
        thread.join(timeout=max(0,deadline-time.monotonic()))
    if len(result)!=1:raise ValueError('Local source bridge refused request')
    # All disk and network work is in the main thread (signal cancellation, bounded regex).
    return handler(result[0])
