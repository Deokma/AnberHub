"""Receipt/provenance-bound update of unchanged standalone native packages.

Only an independently confirmed newer exact official revision is eligible,
with the old verified ZIP available. No game saves are merged or overwritten;
any extra or modified installed path blocks the operation. Old package is
retained in a unique hidden backup outside ROMs. No gamelist modification.
"""
from dataclasses import dataclass
import hashlib,json,re,tempfile,zipfile
from pathlib import Path,PurePosixPath
from link import transport
from link_v2.usb_installs import USB,PORTS,AUTO,PM,ROOT,_Temporary,_q
from link_v2.direct_port_install import _prepare
from link_v2.port_updates import check_updates_usb,fetch_official_catalog

_CANCEL=lambda:False
_PROGRESS=lambda *a:None

@dataclass(frozen=True)
class UpdateResult:
    package:str
    destination:str
    backup:str
    files:int
    old_checksum:str
    new_checksum:str
    status:str='updated'


def _previous_entry(root,check):
    rows=json.loads((Path(root)/'docs/catalog.json').read_text(encoding='utf-8'))['entries']
    exact=[r for r in rows if r.get('source')=='PortMaster' and r.get('id')=='pm:'+check.package.casefold()
           and r.get('package')==check.package and str(r.get('checksum','')).lower()==check.installed_md5]
    if len(exact)!=1:raise ValueError('Previous exact official package metadata missing')
    return exact[0]


def _manifest(path):
    out={}
    with zipfile.ZipFile(path) as z:
        for i in z.infolist():
            name=i.filename
            if i.is_dir():raise ValueError('Unexpected prepared directory member')
            with z.open(i) as f:digest=hashlib.file_digest(f,'sha256').hexdigest()
            out[name]=['f',i.file_size,digest]
            for parent in PurePosixPath(name).parents:
                if parent!=PurePosixPath('.'):out.setdefault(str(parent),['d',0,''])
    return out


def _dependencies(usb,plan):
    if usb.alias_exists(AUTO+'/'+plan.package):raise ValueError('Pending PortMaster archive blocks safe update')
    if plan.system_libraries:
        cache=usb.shell('/sbin/ldconfig -p').decode('utf-8','replace')
        native=set(re.findall(r'(?m)^\s*([^\s]+) \(libc6,AArch64\) => /[^\r\n]+',cache))
        if set(plan.system_libraries)-native:raise ValueError('Required new native libraries missing')
    for p in plan.interpreters:
        if not usb.exists(p,'f'):raise ValueError('Required native linker missing')
    if plan.needs_pm_runtime:
        for n in ('control.txt','mod_knulli.txt','gptokeyb'):
            if not usb.exists(PM+'/'+n,'f'):raise ValueError('Required PortMaster runtime helper missing')


def update_verified_usb(serial,record,old_source,new_source,cancel=_CANCEL,progress=_PROGRESS,*,root=ROOT,device_factory=USB,catalog_fetch=fetch_official_catalog):
    """Explicitly selected fresh newer release, old and new local verified ZIPs.

    This is deliberately separate from detection: callers must obtain explicit
    update authorization and provide both the known old and newer local files.
    No arbitrary caller catalog entry is accepted. New metadata comes from the
    current official catalog; old metadata from the project's previous catalog.
    """
    checks=check_updates_usb(serial,[record],cancel,progress,root=root,device_factory=device_factory,catalog_fetch=catalog_fetch)
    if len(checks)!=1 or not checks[0].update_available or checks[0].state!='update_available' or not checks[0].latest_entry:
        raise ValueError('No independently confirmed newer official package')
    check=checks[0];old_entry=_previous_entry(root,check)
    with tempfile.TemporaryDirectory(prefix='link-update-') as d:
        base=Path(d);old_work=base/'old';new_work=base/'new';latest_root=base/'latest';old_work.mkdir();new_work.mkdir();(latest_root/'docs').mkdir(parents=True)
        # Only the independently fetched, validated exact official entry enters
        # this private snapshot, never externally supplied arbitrary metadata.
        (latest_root/'docs/catalog.json').write_text(json.dumps({'entries':[check.latest_entry]}),encoding='utf-8')
        old,old_zip=_prepare(old_entry,old_source,old_work,root,cancel,progress)
        new,new_zip=_prepare(check.latest_entry,new_source,new_work,latest_root,cancel,progress)
        if (old.package,old.launcher,old.folder)!=(new.package,new.launcher,new.folder) or old.package!=check.package or record.get('location')!=PORTS+'/'+old.launcher:
            raise ValueError('Update would change exact package edition or ownership paths')
        usb=device_factory(serial);_dependencies(usb,new);transport._check(cancel)
        manifest=base/'manifest.json';manifest.write_text(json.dumps({'old':_manifest(old_zip),'new':_manifest(new_zip)},separators=(',',':')),encoding='utf-8')
        helper=Path(__file__).with_name('port_update_swap.py')
        stage=_Temporary(usb);failure=None
        try:
            hashes={}
            for local,name in ((new_zip,'payload.part'),(manifest,'manifest.json'),(helper,'swap.py')):
                transport._check(cancel)
                with local.open('rb') as f:sha=hashlib.file_digest(f,'sha256').hexdigest()
                dest=stage.put(local,name,cancel);usb.readback(dest,local.stat().st_size,sha,cancel,stage._ancestors(dest));hashes[name]=sha
            _dependencies(usb,new);transport._check(cancel);progress(1,2,'verified_update')
            # Never interrupt an in-progress swap. Trusted helper is SHA-verified
            # immediately before execution; it processes only exact owned paths.
            if hasattr(usb,'update_swap_fixture'):
                result=usb.update_swap_fixture(stage,new,hashes)
            else:
                helper_path=stage.path+'/swap.py';guard=usb.guard(stage._ancestors(helper_path))
                cmd=guard+' && test "$(sha256sum -- '+_q(helper_path)+' | cut -d\' \' -f1)" = '+_q(hashes['swap.py'])+' && python3 '+_q(helper_path)+' '+' '.join(_q(v) for v in (stage.path,usb.roots[PORTS],stage.identity,new.launcher,new.folder,hashes['payload.part'],hashes['manifest.json']))
                if len(cmd.encode())>3800:raise ValueError('Update command exceeds legacy ADB limit')
                result=json.loads(usb.shell(cmd,timeout=1800).decode('utf-8','strict'))
            if result.get('status')=='failed':raise RuntimeError(result.get('reason') or 'Update not verified; inspect before retry')
            backup=result.get('backup','')
            if result.get('status')!='updated' or result.get('files')!=new.count or not re.fullmatch(r'/userdata/\.anberhub-port-update-[A-Za-z0-9_]+',backup):raise RuntimeError('Update result unverified; inspect before retry')
            if not usb.exists(PORTS+'/'+new.launcher,'f') or not usb.exists(PORTS+'/'+new.folder,'d') or not usb.exists(backup+'/'+new.launcher,'f') or not usb.exists(backup+'/'+new.folder,'d'):
                raise RuntimeError('Update or retained backup missing; inspect before retry')
            progress(2,2,'updated')
            return UpdateResult(new.package,PORTS+'/'+new.launcher,backup,result['files'],check.installed_md5,check.latest_md5)
        except BaseException as exc:
            failure=exc;raise
        finally:
            try:stage.cleanup()
            except Exception as exc:
                if failure is not None:raise RuntimeError('Update not fully confirmed; retain and inspect exact stage '+stage.path+': '+str(failure)) from failure
                raise RuntimeError('Update completed but hidden stage needs inspection: '+stage.path) from exc
