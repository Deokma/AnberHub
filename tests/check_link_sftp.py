"""Real encrypted SFTP integration test, using fake game data and only localhost."""
import pathlib, socket, os, sys, stat, tempfile, threading, unittest
import paramiko
ROOT=pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'link'))
import link_core as core
import link_mailbox as mailbox

class Auth(paramiko.ServerInterface):
    def check_auth_password(self,username,password):
        return paramiko.AUTH_SUCCESSFUL if (username,password)==('muos','fixture-only') else paramiko.AUTH_FAILED
    def get_allowed_auths(self,username): return 'password'
    def check_channel_request(self,kind,chanid):
        return paramiko.OPEN_SUCCEEDED if kind=='session' else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

class FixtureSFTP(paramiko.SFTPServerInterface):
    def __init__(self,server,*args,root,**kwargs):super().__init__(server,*args,**kwargs);self.root=root
    def path(self,s):
        p=self.root.joinpath(*s.strip('/').split('/'));
        if not p.resolve().is_relative_to(self.root.resolve()):raise PermissionError(s)
        return p
    def resolve(self,method,*args):
        try:return method(*args)
        except OSError as e:return paramiko.SFTPServer.convert_errno(e.errno)
    def list_folder(self,s):
        def work():
            out=[]
            for p in self.path(s).iterdir():
                a=paramiko.SFTPAttributes.from_stat(p.lstat());a.filename=p.name;out.append(a)
            return out
        return self.resolve(work)
    def lstat(self,s):return self.resolve(lambda:paramiko.SFTPAttributes.from_stat(self.path(s).lstat()))
    stat=lstat
    def open(self,s,flags,attr):
        def work():
            fd=os.open(self.path(s),flags|os.O_BINARY if os.name=='nt' else flags,0o600)
            mode='r+b' if flags&os.O_RDWR else 'wb' if flags&os.O_WRONLY else 'rb'
            f=os.fdopen(fd,mode);h=paramiko.SFTPHandle(flags);h.readfile=f;h.writefile=f;return h
        return self.resolve(work)
    def mkdir(self,s,attr):return self.resolve(lambda:(self.path(s).mkdir(),paramiko.SFTP_OK)[1])
    def remove(self,s):return self.resolve(lambda:(self.path(s).unlink(),paramiko.SFTP_OK)[1])
    def rename(self,a,b):
        def work():
            if self.path(b).exists():return paramiko.SFTP_FAILURE
            self.path(a).rename(self.path(b));return paramiko.SFTP_OK
        return self.resolve(work)

    def posix_rename(self,a,b):
        def work():
            os.replace(self.path(a),self.path(b));return paramiko.SFTP_OK
        return self.resolve(work)

def main():
    with tempfile.TemporaryDirectory() as tmp:
        root=pathlib.Path(tmp);dev=root/'device';dest=dev/'Primary Storage'/'ROMS'/'Ports'/'fallout2';dest.mkdir(parents=True)
        app=dest.parent/'anberhub';app.mkdir()
        (app/'link-request.tsv').write_bytes(b'ANBERHUB-LINK\t1\n'+b'a'*32+b'\tpm:fallout2.zip\n')
        src=root/'source';src.mkdir()
        for name in core.REQUIRED:(src/name).write_bytes((name+' test').encode())
        (src/'data').mkdir();(src/'data'/'fixture.txt').write_bytes(b'fake asset data')
        key=paramiko.RSAKey.generate(2048)
        sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(1);port=sock.getsockname()[1]
        errors=[];closed=threading.Event()
        def server():
            t=None
            try:
                s,_=sock.accept();t=paramiko.Transport(s);t.add_server_key(key);t.set_subsystem_handler('sftp',paramiko.SFTPServer,FixtureSFTP,root=dev);t.start_server(server=Auth());closed.wait(30)
            except Exception as e:errors.append(str(e))
            finally:
                if t:t.close()
                sock.close()
        thread=threading.Thread(target=server,daemon=True);thread.start()
        t=client=None
        try:
            fingerprint=[]
            t,client=core.connect('127.0.0.1',port,'fixture-only',lambda a,f:(fingerprint.append(f) or True))
            assert fingerprint[0].startswith('SHA256:')
            request=mailbox.find_request(client,core.STORAGE[0]);assert request.catalog_id=='pm:fallout2.zip'
            mailbox.write_status(client,request,'awaiting')
            plan=core.prepare(src);total=sum(i.size for i in plan)
            mailbox.write_status(client,request,'working',0,total)
            core.transfer(client,core.STORAGE[0],plan)
            mailbox.write_status(client,request,'complete',total,total)
            assert mailbox.read_status(client,request)==('complete',total,total)
            for item in plan:assert (dest/item.name).read_bytes()==item.source.read_bytes()
            core.transfer(client,core.STORAGE[0],plan)
            assert not list(dest.rglob('*.part'))
            print('Real SFTP localhost: host key, password, encrypted transfer, SHA-256 readback, request/status mailbox, repeat: PASS')
        finally:
            if client:client.close()
            if t:t.close()
            closed.set();thread.join(5)
        assert not errors,errors

if __name__=='__main__':main()
