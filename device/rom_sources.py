"""Neutral, opt-in ROM source management for authorized files only."""
import os
import hashlib
import http.client
import time
import re
import tempfile
from pathlib import Path
from urllib.parse import unquote, urlsplit

import providers
import source_bridge
import systems
import rom_install

LIST_FILE='.rom-list.tsv'
MAX_LIST_BYTES=2*1024*1024
MAX_BASENAME_BYTES=255


def selected_system(app,system_id):
    available=systems.load_systems(app)
    if not isinstance(system_id,str) or system_id not in available:
        raise ValueError('Unknown system')
    return available[system_id]


def _configs(app,required=False):
    path=app/'sources.json'
    if not path.exists() and not path.is_symlink():
        if required:raise ValueError('Import sources.json first')
        return {}
    return providers.load_configs(path)


def _eligible(config,system_id):
    return providers.source_supports(config,system_id)


def _safe_field(value,limit=4096):
    if not isinstance(value,str) or len(value.encode('utf-8'))>limit:
        return False
    return not any(ord(ch)<32 or 127<=ord(ch)<=159 or ord(ch) in (0x2028,0x2029) for ch in value)


def _filename(url,system):
    # The final URL path, not Content-Disposition or a query string, supplies a filename.
    # Percent decoding happens once and may not introduce a path separator or control characters.
    name=unquote(urlsplit(url).path.rsplit('/',1)[-1],errors='strict')
    if (not name or name.startswith('.') or name.endswith(('.', ' '))
            or any(ch in name for ch in '/\\:') or not _safe_field(name,MAX_BASENAME_BYTES)):
        raise ValueError('Invalid ROM filename')
    extensions=set(system['extensions'])|set(system['archive_extensions'])
    if not systems.extension(name,extensions):
        raise ValueError('Unsupported ROM extension')
    return name


def accepts_url(url,system):
    try:
        _filename(url,system)
        return True
    except (ValueError,UnicodeError):
        return False


def catalog_item_token(config,system,item):
    # Not an authorization token: bind the UI selection to validated cache metadata.
    return hashlib.sha256((providers._catalog_fingerprint(config)+'\0'+system+'\0'+item['url']+'\0'+item['title']).encode()).hexdigest()


def catalog_downloadable(config,system,item):
    # Allow catalog shortcut for sources that declare a resolve chain
    # (ajax_steps or archive_patterns) and don't rely on inline script extraction.
    if config.get('ajax_steps') or config.get('archive_patterns'):
        return bool(not config.get('inline_patterns') and not accepts_url(item['url'],system))
    return bool(config.get('required_license') and not config.get('ajax_steps')
                and not config.get('inline_patterns') and not accepts_url(item['url'],system))


def write_list(app,system_id,status,refresh=False,source_id=None,load_more=False):
    status.write('checking','Loading catalog...' if source_id is not None else 'Reading ROM platforms')
    
    # Check and migrate legacy ROMs if needed
    if system_id != 'all':
        try:
            migrated = rom_install.migrate_legacy_roms(app, system_id, status)
            if migrated:
                status.write('checking', f'Migrated {len(migrated)} ROM(s) to new location')
        except (ValueError, OSError):
            # Migration failed, but continue anyway
            pass
    
    registry=systems.load_systems(app)
    if system_id!='all' and system_id not in registry:
        raise ValueError('Unknown system')
    rows=['ANBERHUB-ROMS\t1']
    used=len(rows[0])+1
    def add(*fields):
        nonlocal used
        # The file protocol is deliberately not allowed to publish source URLs, cookies,
        # parser templates or any provider credentials.
        if not all(_safe_field(x) for x in fields):
            raise ValueError('Invalid ROM list')
        row='\t'.join(fields)
        used+=len(row.encode('utf-8'))+1
        if used>MAX_LIST_BYTES or len(rows)>=8192:
            raise ValueError('Invalid ROM list')
        rows.append(row)
    for sid,system in registry.items():
        add('system',sid,system['name'],system['emulator_hint'])
    configs=_configs(app)
    eligible={cid:c for cid,c in configs.items() if system_id=='all' or _eligible(c,system_id)}
    if source_id is not None:
        if system_id=='all' or source_id not in eligible or 'catalog' not in eligible[source_id]:
            raise ValueError('Invalid catalog')
    for cid,config in eligible.items():
        mapping=config.get('platform_map',{})
        scoped=[sid for sid in registry if _eligible(config,sid)]
        # Keep the original four-column source row and add explicit scope rows.
        add('source',cid,config['name'],config.get('system','') if not mapping else '')
        if mapping or 'catalog' in config:
            for sid in scoped:add('scope',cid,sid,'1' if 'catalog' in config else '0')
            # A mapping to no known ROM system is not universal.
            if not scoped:add('scope',cid,'-','0')
    if system_id!='all':
        target,fallback=systems.rom_target(app,system_id,create=False)
        add('path',system_id,str(target),'1' if fallback else '0')
        for basename, size, _ in rom_install.list_roms(app, system_id):
            if not _safe_field(basename,MAX_BASENAME_BYTES):
                continue
            add('rom',system_id,basename,str(size))
    catalog_errors=[];catalog_items=0;truncated=False
    if system_id!='all':
        deadline=time.monotonic()+120
        for cid,config in eligible.items():
            if 'catalog' not in config or (source_id is not None and cid!=source_id):continue
            data=providers.read_catalog_cache(app,config,system_id)
            # Opening the platform itself is cache-only. A selected source or
            # explicit refresh starts network requests for catalog metadata.
            stale=data is None or time.time()-data['fetched_at']>=providers.CATALOG_TTL
            fetch=refresh or load_more or (source_id is not None and stale)
            if fetch and time.monotonic()<deadline:
                try:
                    data=providers.catalog_cached(app,config,system_id,refresh=refresh,load_more=load_more,
                         progress=lambda detail:status.write('checking',detail))
                except (OSError,ValueError,http.client.HTTPException) as exc:
                    catalog_errors.append(providers.catalog_error_reason(exc)) # Preserve old valid cache.
            elif fetch:catalog_errors.append('Catalog request time limit exceeded')
            if not data:continue
            add('catalog-state',cid,str(data.get('pages_loaded',0)),'0' if data.get('exhausted',True) else '1')
            for item in data['items']:
                if catalog_items>=1500 or used+len(item['title'].encode('utf-8'))+128>MAX_LIST_BYTES:
                    truncated=True;break
                token=catalog_item_token(config,system_id,item) if time.time()-data['fetched_at']<providers.CATALOG_TTL else ''
                if catalog_downloadable(config,registry[system_id],item) and token:
                    add('available',cid,item['title'],str(catalog_items),token)
                else:
                    add('available',cid,item['title'],str(catalog_items))
                catalog_items+=1
    destination=app/LIST_FILE
    if destination.is_symlink():
        raise ValueError('Unsafe status path')
    data=('\n'.join(rows)+'\n').encode('utf-8')
    if len(data)>MAX_LIST_BYTES:
        raise ValueError('Invalid ROM list')
    fd,tmp=tempfile.mkstemp(prefix='.rom-list-',dir=app)
    try:
        with os.fdopen(fd,'wb') as out:
            out.write(data)
            out.flush()
            os.fsync(out.fileno())
        os.replace(tmp,destination)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)
    detail='ROM platforms ready'
    if catalog_errors:
        prefix='Catalog fetch failed' if source_id else 'Some source catalogs unavailable'
        detail=f'{prefix} - {catalog_errors[0]} - previous cache kept' if catalog_items else f'{prefix} - {catalog_errors[0]}'
    elif truncated:detail='Catalog display limit reached; refine source settings'
    elif source_id is not None:detail='Catalog ready' if catalog_items else 'No games in catalog'
    status.write('complete',detail)


def download(app,system_id,status,spec,stream):
    system=selected_system(app,system_id)
    match=re.fullmatch(r'parser:([a-z0-9][a-z0-9_-]{0,39})\|(.{1,512})',spec or '')
    if not match:
        raise ValueError('Invalid saved parser source')
    cfgid,gameurl=match.groups()
    config=_configs(app,required=True).get(cfgid)
    if config is None:
        raise ValueError('Source ID not present in sources.json')
    if not _eligible(config,system_id):
        raise ValueError('ROM source does not match system')
    # Explicit URL only; no guessed game slug or default source.
    providers.exact_url(gameurl,config)
    if providers.parts(gameurl).query:
        raise ValueError('Enter source URL without query parameters')
    approved={'operation':'rom','sourceConfig':cfgid,'gameUrl':gameurl,'targetDir':system_id}
    def install(req):
        if req!=approved:
            raise ValueError('Unknown install target')
        client=providers.Client(config)
        resolved=providers.resolve(config,req['gameUrl'],client,
          lambda detail:status.write('checking',detail),accept_url=lambda url:accepts_url(url,system))
        providers.exact_url(resolved,config)
        # ROM destination is chosen from trusted platform data, never from a URL.
        with tempfile.TemporaryDirectory(prefix='.rom-download-',dir=app) as td:
            archive=Path(td)/'source.download'
            status.write('downloading','Downloading your ROM file')
            with client.get(resolved) as (final,response):
                providers.exact_url(final,config)
                filename=_filename(final,system)
                mime=response.getheader('Content-Type','').lower()
                if 'text/html' in mime or 'application/xhtml' in mime:
                    raise ValueError('Source returned HTML instead of a ROM file')
                stream(response,archive,status)
            status.write('checking','Validating ROM archive or file')
            return rom_install.rom_install(archive,app,system_id,status,filename=filename)
    return source_bridge.run(approved,install)


def download_catalog_item(app,system_id,status,spec,stream):
    match=re.fullmatch(r'([a-z0-9][a-z0-9_-]{0,39})\|([a-f0-9]{64})',spec or '')
    if not match:raise ValueError('Invalid catalog selection')
    cid,token=match.groups()
    system=selected_system(app,system_id)
    config=_configs(app,required=True).get(cid)
    if not config or 'catalog' not in config or not _eligible(config,system_id):
        raise ValueError('Invalid catalog selection')
    data=providers.read_catalog_cache(app,config,system_id)
    if not data or time.time()-data['fetched_at']>=providers.CATALOG_TTL:
        raise ValueError('Catalog changed; Start Refresh')
    item=next((i for i in data['items'] if catalog_item_token(config,system_id,i)==token),None)
    if not item or not catalog_downloadable(config,system,item):
        raise ValueError('Catalog item requires authorized download')
    return download(app,system_id,status,'parser:'+cid+'|'+item['url'],stream)


def dispatch(action,app,system_id,status,value=None,*,stream,import_config):
    if action in ('rom-list','rom-list-refresh'):
        return write_list(app,system_id,status,refresh=action=='rom-list-refresh')
    if action in ('catalog','catalog-refresh','catalog-load-more'):
        return write_list(app,system_id,status,refresh=action=='catalog-refresh',source_id=value,load_more=action=='catalog-load-more')
    if action=='catalog-get':
        return download_catalog_item(app,system_id,status,value,stream)
    if action=='rom-config':
        if system_id!='all':
            selected_system(app,system_id)
        return import_config(app,status,value)
    if action=='rom':
        return download(app,system_id,status,value,stream)
    if action=='rom-delete':
        selected_system(app,system_id)
        # The native UI explicitly confirms a single selected file deletion.
        rom_install.delete_rom(app,system_id,value)
        status.write('complete','Selected ROM removed')
        return
    if action=='rom-launch':
        selected_system(app,system_id)
        # Launch ROM file
        import rom_launch
        rom_launch.launch(app,system_id,value,status=status)
        status.write('complete',f'Launched {value}')
        return
    raise ValueError('Unsupported store')
