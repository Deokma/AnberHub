"""Optional libarchive reader for 7z/RAR. Never asks libarchive to write paths."""
import ctypes as C, ctypes.util, os, shutil, stat, time
from pathlib import Path

DECOMPRESSION_TIMEOUT = 600
MISSING_FORMAT = "7z or RAR requires libarchive on this firmware"

def unpack(archive,out,*,safe_component,max_files,max_bytes):
    name=ctypes.util.find_library('archive')
    try:lib=C.CDLL(name or 'libarchive.so.13')
    except OSError:raise ValueError(MISSING_FORMAT)
    def bind(n,result,*args):
        f=getattr(lib,n);f.restype=result;f.argtypes=args;return f
    P=C.c_void_p;I=C.c_int;S=C.c_char_p
    new=bind('archive_read_new',P);free=bind('archive_read_free',I,P)
    filters=bind('archive_read_support_filter_none',I,P)
    formats=[]
    for suffix in ('7zip','rar','rar5'):
        f=getattr(lib,'archive_read_support_format_'+suffix,None)
        if f is not None:
            f.restype=I;f.argtypes=(P,);formats.append(f)
    if not formats:raise ValueError(MISSING_FORMAT)
    open_file=bind('archive_read_open_filename',I,P,S,C.c_size_t);next_entry=bind('archive_read_next_header',I,P,C.POINTER(P))
    pathname=bind('archive_entry_pathname_utf8',S,P);typ=bind('archive_entry_filetype',C.c_uint,P);size=bind('archive_entry_size',C.c_int64,P)
    symlink=bind('archive_entry_symlink',S,P);hardlink=bind('archive_entry_hardlink',S,P)
    read=bind('archive_read_data',C.c_ssize_t,P,P,C.c_size_t)
    def check(code):
        if code!=0:raise ValueError('Unsupported or damaged 7z or RAR archive')
    a=new();
    if not a:raise ValueError('Cannot allocate archive reader')
    try:
        check(filters(a))
        # Unsupported optional decoders must not disable the available ones.
        registered=[f(a)==0 for f in formats]
        if not any(registered):raise ValueError(MISSING_FORMAT)
        check(open_file(a,os.fsencode(archive),1024*1024))
        seen=set();total=0;free_space=max(0,shutil.disk_usage(out).free-8*1024*1024);buf=C.create_string_buffer(1024*1024)
        while True:
            entry=P();rc=next_entry(a,C.byref(entry))
            if rc==1:break
            check(rc);raw=pathname(entry)
            if not raw:raise ValueError('Invalid archive path')
            name=raw.decode('utf-8','strict').rstrip('/');parts=name.split('/')
            if not name or len(parts)>24 or any(not part for part in parts):raise ValueError('Unsafe archive path')
            for part in parts:safe_component(part)
            key=name.casefold()
            if key in seen or len(seen)>=max_files:raise ValueError('Duplicate or excessive archive members')
            seen.add(key);kind=typ(entry);length=size(entry)
            if symlink(entry) or hardlink(entry) or kind not in (stat.S_IFREG,stat.S_IFDIR) or length<0:raise ValueError('Unsafe archive member')
            total+=length
            if total>min(max_bytes,free_space):raise ValueError('Archive expands beyond available space')
            target=Path(out).joinpath(*parts)
            if kind==stat.S_IFDIR:target.mkdir(parents=True,exist_ok=True);continue
            target.parent.mkdir(parents=True,exist_ok=True);done=0
            with target.open('xb') as f:
                while True:
                    n=read(a,buf,len(buf))
                    if n<0:raise ValueError('Archive decompression failed')
                    if not n:break
                    done+=n
                    if done>length:raise ValueError('Unexpected archive member length')
                    f.write(buf.raw[:n])
            if done!=length:raise ValueError('Incomplete archive member')
    finally:free(a)


def unpack_bounded(archive,out,**kwargs):
    # Isolate native decompression memory and time. Do not execute archive members.
    import resource
    pid=os.fork()
    if pid==0:
        try:
            resource.setrlimit(resource.RLIMIT_AS,(384*1024**2,384*1024**2))
            unpack(archive,out,**kwargs);os._exit(0)
        except ValueError as exc:
            os._exit(2 if str(exc)==MISSING_FORMAT else 1)
        except BaseException:os._exit(1)
    deadline=time.monotonic()+DECOMPRESSION_TIMEOUT
    try:
        while True:
            done,status=os.waitpid(pid,os.WNOHANG)
            if done==pid:break
            remaining=deadline-time.monotonic()
            if remaining<=0:raise ValueError('7z or RAR decompression timed out')
            time.sleep(min(.05,remaining))
    except ChildProcessError:
        # The child has already been reaped. Do not signal a recycled PID.
        raise ValueError('Archive worker unavailable')
    except BaseException:
        try:os.kill(pid,9)
        except ProcessLookupError:pass
        try:os.waitpid(pid,0)
        except ChildProcessError:pass
        raise
    if os.WIFEXITED(status) and os.WEXITSTATUS(status)==2:raise ValueError(MISSING_FORMAT)
    if not os.WIFEXITED(status) or os.WEXITSTATUS(status)!=0:raise ValueError('7z or RAR unavailable, unsafe or exceeds memory limit')
