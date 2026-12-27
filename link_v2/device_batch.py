"""Read-only preflight and explicitly-confirmed sequential game removal batches.

Each row goes through the same exact device_remove entry point as a single game.
No device writes during planning; no cancellation inside one removal. A physical
transaction failure stops subsequent moves; independent eligibility failures are
reported per row. Verified backups are never discarded.
"""
from dataclasses import dataclass,field,replace
import re
import threading
from link_v2.device_remove import inspect_device_removal,remove_device_game

_MAX_BATCH=128
_FIELDS=('id','title','recordType','location','systemId','fileName','sizeBytes','catalogId','package')
_CANCEL=lambda:False
_PROGRESS=lambda done,total,phase:None
_STATE=lambda item:None
_LOCK=threading.RLock()

@dataclass(frozen=True)
class BatchItem:
    index:int
    recordId:str
    title:str
    paths:tuple=()
    eligible:bool=False
    state:str='blocked'
    reason:str=''
    backup:str=''
    gamelistState:str=''
    gamelistReason:str=''
    record:tuple=field(default=(),repr=False)

@dataclass(frozen=True)
class DeviceBatchPlan:
    serial:str
    items:tuple
    @property
    def eligibleCount(self):return sum(x.eligible for x in self.items)
    @property
    def blockedCount(self):return sum(x.state=='blocked' for x in self.items)
    @property
    def cancelledCount(self):return sum(x.state=='cancelled' for x in self.items)

@dataclass(frozen=True)
class DeviceBatchResult:
    serial:str
    items:tuple
    @property
    def completedCount(self):return sum(x.state=='complete' for x in self.items)
    @property
    def errorCount(self):return sum(x.state=='error' for x in self.items)
    @property
    def cancelledCount(self):return sum(x.state=='cancelled' for x in self.items)
    @property
    def blockedCount(self):return sum(x.state=='blocked' for x in self.items)


def _notify(callback,*args):
    # A UI listener cannot interrupt or invalidate the result of a physical
    # transaction that has already been completed and verified.
    try:callback(*args)
    except Exception:pass


def _freeze(row):
    if not isinstance(row,dict):return ()
    result=[]
    for key in _FIELDS:
        value=row.get(key)
        if ((key=='sizeBytes' and type(value) in (int,float)) or (key!='sizeBytes' and isinstance(value,str) and len(value)<=4096)):
            result.append((key,value))
    return tuple(result)


def _overlap(a,b):
    a=a.casefold();b=b.casefold()
    return a==b or a.startswith(b.rstrip('/')+'/') or b.startswith(a.rstrip('/')+'/')


def _check_serial(serial):
    if not isinstance(serial,str) or not serial or len(serial)>128:raise ValueError('Select a verified KNULLI USB device')


def _plan_identity(serial,row,result):
    return result.serial==serial and result.record_id==row.get('id') and result.kind==row.get('recordType') and bool(result.paths) and all(isinstance(p,str) and p.startswith('/userdata/roms/') for p in result.paths)


def plan_device_batch(serial,records,cancel=_CANCEL,progress=_PROGRESS,*,inspect_fn=inspect_device_removal):
    """Freeze only minimal exact record fields and inspect each selected row."""
    _check_serial(serial)
    if not isinstance(records,(tuple,list)) or not 1<=len(records)<=_MAX_BATCH:
        raise ValueError(f'Select 1–{_MAX_BATCH} installed games')
    frozen=[_freeze(row) for row in records];rows=[dict(row) for row in frozen];items=[]
    # Ambiguous input is blocked rather than silently deduplicated.
    duplicates=set()
    for i,first in enumerate(rows):
        for j,second in enumerate(rows[:i]):
            if ((first.get('id') and first.get('id')==second.get('id')) or
                (first.get('location') and second.get('location') and _overlap(first['location'],second['location']))):
                duplicates.update((i,j))
    stopped=False
    for index,row in enumerate(rows):
        base=BatchItem(index,str(row.get('id','')),str(row.get('title','')),record=frozen[index])
        stopped=stopped or bool(cancel())
        if stopped:item=replace(base,state='cancelled',reason='Batch preflight cancelled')
        elif index in duplicates:item=replace(base,reason='Duplicate or overlapping selected game record')
        elif not row.get('id') or not row.get('location'):item=replace(base,reason='Not an exact installed library record')
        else:
            try:
                result=inspect_fn(serial,row)
                if result.eligible and _plan_identity(serial,row,result):
                    # Do not keep arbitrarily large artwork in batch memory.
                    item=replace(base,eligible=True,state='queued',title=result.title,paths=tuple(result.paths))
                else:item=replace(base,reason=result.reason or 'Current game identity not verified')
            except Exception as exc:item=replace(base,reason=str(exc)[:300])
        items.append(item);_notify(progress,index+1,len(rows),'preflight')
    conflicts=set()
    for i,first in enumerate(items):
        if not first.eligible:continue
        for j,second in enumerate(items[:i]):
            if second.eligible and any(_overlap(a,b) for a in first.paths for b in second.paths):conflicts.update((i,j))
    items=[replace(x,eligible=False,state='blocked',reason='Verified game paths overlap another selected game') if x.index in conflicts else x for x in items]
    return DeviceBatchPlan(serial,tuple(items))


def run_device_batch(plan,cancel=_CANCEL,on_state=_STATE,progress=_PROGRESS,*,inspect_fn=inspect_device_removal,remove_fn=remove_device_game):
    """Call only after explicit user confirmation of this preflight plan."""
    if not isinstance(plan,DeviceBatchPlan) or not 1<=len(plan.items)<=_MAX_BATCH:raise ValueError('Invalid confirmed batch plan')
    _check_serial(plan.serial)
    if any(not isinstance(x,BatchItem) or x.index!=i or x.state not in ('queued','blocked','cancelled') or (x.eligible!=(x.state=='queued')) for i,x in enumerate(plan.items)):
        raise ValueError('Invalid confirmed batch item state')
    queued=[x for x in plan.items if x.eligible]
    if any(not x.recordId or not x.paths or any(not isinstance(p,str) for p in x.paths) for x in queued):raise ValueError('Invalid confirmed record identity')
    if any(a.recordId==b.recordId or any(_overlap(p,q) for p in a.paths for q in b.paths) for i,a in enumerate(queued) for b in queued[:i]):raise ValueError('Overlapping confirmed game paths')
    with _LOCK:
        items=list(plan.items);stop='';total=plan.eligibleCount;done=0
        for i,item in enumerate(items):
            if not item.eligible:
                _notify(on_state,item);continue
            if not stop and cancel():stop='Batch cancelled before next game'
            if stop:
                items[i]=replace(item,state='cancelled',reason=stop);_notify(on_state,items[i]);done+=1;_notify(progress,done,total,'cancelled');continue
            row=dict(item.record)
            # Current read-only preflight immediately before each move, then
            # remove_device_game performs its own fresh verified snapshot.
            try:
                check=inspect_fn(plan.serial,row)
                if (not check.eligible or not _plan_identity(plan.serial,row,check) or tuple(check.paths)!=item.paths or item.recordId!=row.get('id')):
                    raise ValueError(check.reason or 'Current game paths differ from confirmed plan')
            except Exception as exc:
                items[i]=replace(item,state='error',reason=str(exc)[:300]);done+=1;_notify(on_state,items[i]);_notify(progress,done,total,'error');continue
            if cancel():
                stop='Batch cancelled before next game';items[i]=replace(item,state='cancelled',reason=stop);done+=1;_notify(on_state,items[i]);_notify(progress,done,total,'cancelled');continue
            items[i]=replace(item,state='running');_notify(on_state,items[i]);_notify(progress,done,total,'running')
            try:
                # Intentionally do not pass the batch cancellation callback.
                # The current game transaction must finish or fail atomically.
                result=remove_fn(plan.serial,row,cancel=_CANCEL,progress=_PROGRESS)
                if result.serial!=plan.serial or result.record_id!=item.recordId or tuple(result.paths)!=item.paths or not result.backup:
                    raise RuntimeError('Game removal result identity not verified; inspect before proceeding')
                items[i]=replace(item,state='complete',backup=result.backup,gamelistState=result.gamelistState,gamelistReason=result.gamelistReason)
            except Exception as exc:
                detail=str(exc); recovery=re.search(r'/userdata/\.anberhub-game-removed-[0-9a-f]{32}',detail)
                items[i]=replace(item,state='error',reason=detail[:500],backup=recovery.group() if recovery else '')
                stop='Previous game transaction not fully verified; check recovery location before continuing'
            done+=1;_notify(on_state,items[i]);_notify(progress,done,total,items[i].state)
        return DeviceBatchResult(plan.serial,tuple(items))
