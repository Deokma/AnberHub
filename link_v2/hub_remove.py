"""Reversible removal of an unchanged, verified local AnberHub release.

No destructive recursive operation; exact launcher and owned app tree are
moved into a unique hidden backup outside ROM folders. A modified release,
additional file (including settings), or unexpected identity is a blocker.
"""
from dataclasses import dataclass
import hashlib
from pathlib import PurePosixPath
import posixpath
import threading
import uuid

from link import transport
from link_v2.usb_installs import USB,ROOT,PORTS,verify_anberhub_release,_q

_CANCEL=lambda:False
_PROGRESS=lambda done,total,phase:None
_LOCK=threading.RLock()
APP=PORTS+'/anberhub'
LAUNCHER=PORTS+'/AnberHub.sh'
BACKUP_PARENT='/userdata'

@dataclass(frozen=True)
class HubRemovalPlan:
    version:str
    serial:str
    files:tuple
    eligible:bool
    reason:str=''

@dataclass(frozen=True)
class HubRemovalResult:
    version:str
    serial:str
    backup:str
    files:tuple


def _paths(data):
    files={PORTS+'/'+name:content for name,content in data.items()}
    dirs={str(parent) for path in files for parent in PurePosixPath(path).parents if str(parent).startswith(APP) and (str(parent)==APP or str(parent).startswith(APP+'/'))}
    return files,dirs


def _alias_check(usb,path):
    parent,name=posixpath.split(path)
    actual=usb.shell(usb.guard()+f' && find {_q(parent)} -mindepth 1 -maxdepth 1 -iname {_q(name)} -print0')
    if actual!=path.encode()+b'\0': raise ValueError('AnberHub installation missing or ambiguous: '+name)


def _snapshot(usb,data,cancel=_CANCEL,progress=_PROGRESS):
    files,dirs=_paths(data)
    if usb.roots[PORTS].split(':')[0]!=usb.roots[BACKUP_PARENT].split(':')[0]:
        raise ValueError('Backup destination is not on the same filesystem')
    _alias_check(usb,APP); _alias_check(usb,LAUNCHER)
    identities=tuple((d,usb.identity(d)) for d in sorted(dirs))
    if any(identity.split(':')[0]!=usb.roots[PORTS].split(':')[0] for _,identity in identities):
        raise ValueError('Unexpected mounted directory inside AnberHub')
    transport._check(cancel)
    inventory=usb.shell(usb.guard(identities)+f' && timeout 5 find {_q(APP)} -xdev -maxdepth 4 -print0',cancel).split(b'\0')
    if set(x.decode('utf-8','strict') for x in inventory if x)!=dirs|(set(files)-{LAUNCHER}):
        raise ValueError('AnberHub has extra or missing files; settings/user files preserved, removal refused')
    verified=[]
    total=sum(map(len,files.values())); done=0
    for path,content in sorted(files.items()):
        transport._check(cancel)
        size=len(content); digest=hashlib.sha256(content).hexdigest()
        identity=usb.file_identity(path)
        if identity.split(':')[0]!=usb.roots[PORTS].split(':')[0]:
            raise ValueError('Unexpected installed file filesystem')
        usb.readback(path,size,digest,cancel,identities)
        if usb.file_identity(path)!=identity:
            raise ValueError('Installed AnberHub changed during verification')
        verified.append((path,size,digest,identity))
        done+=size; progress(done,total,'verify_readback')
    return identities,tuple(verified)


def inspect_hub_removal(serial,root=ROOT,*,device_factory=USB):
    version=''
    try:
        version,data=verify_anberhub_release(root)
        usb=device_factory(serial)
        _snapshot(usb,data)
        return HubRemovalPlan(version,usb.serial,tuple(sorted(data)),True)
    except Exception as exc:
        return HubRemovalPlan(version,serial,(),False,str(exc)[:300])


def _file_checks(path,size,digest,identity):
    q=_q(path)
    return (f'test -f {q} && test ! -L {q} && test "$(stat -c %s -- {q})" = {size}'
            +f' && test "$(stat -c \'%d:%i:%s:%Y\' -- {q})" = {_q(identity)}'
            +f' && test "$(sha256sum -- {q} | cut -d\' \' -f1)" = {_q(digest)}')


def _release_checks(usb,identities,verified,backup_identity):
    # All expected names already checked. Recheck exact identities, hashes,
    # and count of all entries immediately before the first move.
    count=len(identities)+len(verified)-1
    return (usb.guard((*identities,backup_identity))
            +f' && test "$(timeout 5 find {_q(APP)} -xdev -maxdepth 4 -printf . | wc -c)" = {count}'
            +' && '+' && '.join(_file_checks(*row) for row in verified))


def remove_hub_usb(serial,root=ROOT,cancel=_CANCEL,progress=_PROGRESS,*,device_factory=USB):
    """Explicit confirmed removal only; backup preserves every verified byte.

    If the second non-replacing rename fails, rollback the first only if it
    is still the identical verified launcher and its original path is empty.
    Transport interruption leaves the unique backup for manual recovery.
    """
    with _LOCK:
        version,data=verify_anberhub_release(root)
        usb=device_factory(serial)
        identities,verified=_snapshot(usb,data,cancel,progress)
        transport._check(cancel)
        backup=BACKUP_PARENT+'/.anberhub-removed-'+uuid.uuid4().hex
        backup_identity=(backup,usb.mkdir(backup))
        try:
            if backup_identity[1].split(':')[0]!=usb.roots[PORTS].split(':')[0]:
                raise ValueError('Backup filesystem changed')
            # After starting publication, do not interrupt between renames.
            launcher_backup=backup+'/AnberHub.sh'; app_backup=backup+'/anberhub'
            ql,qa,bl,ba=map(_q,(LAUNCHER,APP,launcher_backup,app_backup))
            check=_release_checks(usb,identities,verified,backup_identity)
            launcher=next(r for r in verified if r[0]==LAUNCHER)
            rollback=_file_checks(launcher_backup,*launcher[1:])
            move=(check+f' && test ! -e {bl} && test ! -L {bl} && test ! -e {ba} && test ! -L {ba}'
                  +f' && mv --no-copy -nT -- {ql} {bl} && test ! -e {ql} && test ! -L {ql}'
                  +f' && ( (mv --no-copy -nT -- {qa} {ba} && test ! -e {qa} && test ! -L {qa})'
                  +f' || ( {usb.guard((backup_identity,))} && {rollback} && test ! -e {ql} && test ! -L {ql}'
                  +f' && test -d {qa} && test ! -L {qa} && mv --no-copy -nT -- {bl} {ql}; false ) )')
            usb.shell(move,timeout=120)
            if usb.alias_exists(LAUNCHER) or usb.alias_exists(APP):
                raise RuntimeError('Original launcher or app path still present')
            # Verify backup bytes and same file identity, not just path absence.
            for path,size,digest,identity in verified:
                moved=backup+path[len(PORTS):]
                if usb.file_identity(moved)!=identity:
                    raise RuntimeError('Backup file identity differs')
                usb.readback(moved,size,digest,extra=(backup_identity,))
            progress(sum(map(len,data.values())),sum(map(len,data.values())),'removed')
            return HubRemovalResult(version,usb.serial,backup,tuple(sorted(data)))
        except BaseException as exc:
            # Never recursively clean up, even on partial publication. Empty
            # backup is harmless; nonempty backup is recoverable evidence.
            raise RuntimeError(f'AnberHub removal not fully verified; inspect original paths and retained backup {backup}. {exc}') from exc
