"""Curated source validation and preparation for AnberHub Link.
Paths are local user-selected files only. A matching layout is not proof of purchase.
"""
from pathlib import Path
import os, stat, hashlib, fnmatch, socket
from dataclasses import dataclass
from recipes import RECIPES, DEFAULT_RECIPE, Recipe
import store_discovery as stores
import transport as sftp

PORT=DEFAULT_RECIPE.port_dir
APPID=DEFAULT_RECIPE.appid
TITLE=DEFAULT_RECIPE.title
REQUIRED=DEFAULT_RECIPE.required_files
STORAGE=('Primary Storage','Secondary Storage','External Storage')
BLOCK=1024*1024
MAX_FILES=20000
MAX_FILE_BYTES=(1<<40)

@dataclass(frozen=True)
class Item:
    source: Path
    name: str
    size: int
    sha256: str

def digest(stream,cancel=lambda:False):
    h=hashlib.sha256()
    while True:
        if cancel():raise InterruptedError('Cancelled')
        block=stream.read(BLOCK)
        if not block:return h.hexdigest()
        h.update(block)

def safe_component(name):
    if (not name or name in ('.','..') or any(c in name for c in '/\\:\x00') or any(ord(c)<32 for c in name)
        or name.endswith(('.', ' '))):raise ValueError('Unsafe file name')
    return name

def plain(path):
    s=path.lstat()
    return not path.is_symlink() and not (getattr(s,'st_file_attributes',0)&0x400)

def find_child(root,name):
    safe_component(name)
    matches=[p for p in root.iterdir() if p.name.casefold()==name.casefold()]
    if len(matches)!=1:raise ValueError(f'Missing or ambiguous: {name}')
    p=matches[0]
    if not plain(p):raise ValueError(f'Linked path refused: {name}')
    return p

def get_recipe(recipe):
    if isinstance(recipe,str):recipe=RECIPES.get(recipe)
    if not isinstance(recipe,Recipe) or RECIPES.get(recipe.catalog_id)!=recipe:raise ValueError('Unknown or untrusted game recipe')
    return recipe

def valid_source(root,recipe=DEFAULT_RECIPE):
    try:
        recipe=get_recipe(recipe)
        return bool(stores.source_matches(Path(root),recipe))
    except (OSError,ValueError):return False

def discover(recipe=DEFAULT_RECIPE):
    return stores.discover(get_recipe(recipe))

def steam_candidates(roots,recipe=DEFAULT_RECIPE):
    return stores.steam_candidates(roots,get_recipe(recipe))

def prepare(root,cancel=lambda:False,progress=lambda _:None,recipe=DEFAULT_RECIPE):
    recipe=get_recipe(recipe)
    root=Path(root)
    if not valid_source(root,recipe):
        required=', '.join((*recipe.required_files,*recipe.required_dirs))
        raise ValueError(f'Select the installed {recipe.title} folder. Required: {required}.')
    if not plain(root):raise ValueError('Linked source directory refused')
    files=[(find_child(root,n),n) for n in recipe.required_files]
    for pattern in recipe.file_patterns:
        if not pattern or any(x in pattern for x in ('/','\\',':')):raise ValueError('Invalid recipe pattern')
        matched=[p for p in root.iterdir() if fnmatch.fnmatchcase(p.name.casefold(),pattern.casefold())]
        for p in matched:
            if not plain(p) or not p.is_file():raise ValueError('Linked or non-file source refused')
            files.append((p,safe_component(p.name)))
    stack=[(find_child(root,n),n) for n in recipe.copy_tree_dirs]
    seen_dirs=set()
    while stack:
        folder,prefix=stack.pop()
        if cancel():raise InterruptedError('Cancelled')
        if prefix.casefold() in seen_dirs or len(seen_dirs)>=MAX_FILES:raise ValueError('Ambiguous or excessive source directories')
        seen_dirs.add(prefix.casefold())
        if not plain(folder) or not folder.is_dir():raise ValueError('Unsafe source directory')
        for p in sorted(folder.iterdir(),key=lambda x:x.name.casefold()):
            if cancel():raise InterruptedError('Cancelled')
            name=safe_component(p.name)
            if name.casefold() in ('savegame','saves','savegames','__pycache__') or name.lower().endswith(('.log','.bak','.tmp','.sav')):continue
            if not plain(p):raise ValueError('Linked data file refused')
            rel=prefix+'/'+name
            if p.is_dir():stack.append((p,rel))
            elif p.is_file():files.append((p,rel))
            else:raise ValueError('Non-regular input file refused')
            if len(files)+len(stack)>MAX_FILES:raise ValueError('Too many files')
    items=[]; seen={}
    for path,name in files:
        prior=seen.get(name.casefold())
        if prior is not None:
            if prior==(path,name):continue
            raise ValueError('Case-colliding paths')
        seen[name.casefold()]=(path,name)
        if cancel():raise InterruptedError('Cancelled')
        before=path.lstat()
        if not plain(path) or not stat.S_ISREG(before.st_mode) or not 0<=before.st_size<=MAX_FILE_BYTES:raise ValueError('Unsafe source file')
        progress('Checking '+name)
        with path.open('rb') as f:sha=digest(f,cancel)
        after=path.lstat()
        if not plain(path) or (before.st_size,before.st_mtime_ns,before.st_ino)!=(after.st_size,after.st_mtime_ns,after.st_ino):
            raise ValueError('Source file changed: '+name)
        items.append(Item(path,name,before.st_size,sha))
    if not items:raise ValueError('No original game files found')
    return items

private_address=sftp.private_address
connect=sftp.connect
device_folder=sftp.device_folder
transfer=sftp.transfer
remote_sha=sftp.remote_sha
