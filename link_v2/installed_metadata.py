"""Bounded installed-port metadata and explicitly referenced local artwork."""
import base64
import json
import re
import shlex
import xml.etree.ElementTree as ET

MAX_IMAGE = 512 * 1024
MAX_XML = 256 * 1024
MAX_MANIFEST = 64 * 1024


def marker(header, name):
    matches = re.findall(rb'(?m)^\s*#\s*PORTMASTER:\s*([A-Za-z0-9._+-]{1,120}\.zip),\s*([^\r\n]+)', header)
    valid = {pkg.decode('ascii') for pkg, launcher in matches if launcher.decode('utf-8', 'replace').strip() == name}
    return next(iter(valid)) if len(valid) == 1 else None


def is_owned(manifest, package, launcher, folder):
    try:
        data = json.loads(manifest)
        items = data['items']
        # Do not silently omit other claimed files, shared folders or nested paths.
        return data['name'] == package and isinstance(items, list) and set(items) == {launcher, folder + '/'}
    except (ValueError, KeyError, TypeError):
        return False


def read_adb(dev, path, limit):
    if not dev.exists(path):
        return None
    q = shlex.quote(path)
    raw = dev.shell('stat -c %s -- ' + q).strip()
    if not raw.isdigit() or not 0 < int(raw) <= limit:
        return None
    # Base64 avoids binary modification by KNULLI's legacy ADB PTY.
    data = base64.b64decode(b''.join(dev.shell('head -c ' + str(limit+1) + ' -- ' + q + ' | base64').split()), validate=True)
    return data if len(data) == int(raw) else None


def image_url(data):
    if not data or len(data)>MAX_IMAGE:
        return ''
    if data.startswith(b'\x89PNG\r\n\x1a\n'):
        mime='image/png'
    elif data.startswith(b'\xff\xd8\xff'):
        mime='image/jpeg'
    elif data.startswith(b'RIFF') and data[8:12]==b'WEBP':
        mime='image/webp'
    else:
        return ''
    return 'data:' + mime + ';base64,' + base64.b64encode(data).decode('ascii')


def display_size(size):
    if size >= 1024**3: return f'{size/1024**3:.2f} GB'
    if size >= 1024**2: return f'{size/1024**2:.1f} MB'
    if size >= 1024: return f'{size/1024:.1f} KB'
    return f'{size} B'


def set_size(row, length, basis='file_bytes'):
    row.update(sizeBytes=length,size=display_size(length),demoSize=display_size(length),installedSizeKnown=True,installedSizeBasis=basis)


def adb_port(dev, row, ports, launcher, header, folders, artwork=True):
    """Only exact marker+manifest-owned package sibling, never follow links."""
    package = marker(header, launcher)
    if not package: return
    folder = package[:-4]
    if folder not in folders: return
    root = ports + '/' + folder
    if not dev.exists(root,'d'): return
    owned=False
    try:
        manifest = read_adb(dev,root+'/port.json',MAX_MANIFEST)
        if not manifest or not is_owned(manifest,package,launcher,folder): return
        owned=True
        raw = dev.shell('timeout 8 du -s -B1 -x -- ' + shlex.quote(root) + ' ' + shlex.quote(ports+'/'+launcher))
        lines=raw.decode('utf-8','strict').splitlines()
        counts={}
        for line in lines:
            if not line.strip(): continue
            n,path=line.split('\t',1)
            if not n.isdigit() or path in counts: return
            counts[path]=int(n)
        if set(counts)=={root,ports+'/'+launcher}:
            set_size(row,sum(counts.values()),'allocated_bytes')
    except Exception:
        pass
    # Keep official remote art fallback when no local image is available.
    if not owned or not artwork: return
    try:
        art=image_url(read_adb(dev,root+'/cover.png',MAX_IMAGE))
        if art: row.update(art=art,artSource='Local console artwork')
    except Exception:
        pass


def xml_cover_map(raw):
    if not raw or len(raw)>MAX_XML or re.search(rb'<!\s*(?:DOCTYPE|ENTITY)', raw,re.I): return {}
    try: root=ET.fromstring(raw)
    except ET.ParseError: return {}
    result={}
    for node in root.findall('game'):
        path=node.findtext('path','')
        image=node.findtext('image','')
        if not path.startswith('./') or not image.startswith('./images/'): continue
        name=path[2:]; filename=image[len('./images/'):]
        if not name or not filename or any(c in name+filename for c in '/\\:\x00') or name.startswith('.') or filename.startswith('.') or not re.search(r'\.(?:png|jpe?g|webp)$',filename,re.I): continue
        if name in result: result[name]=''  # ambiguous metadata
        else: result[name]=filename
    return {k:v for k,v in result.items() if v}


def adb_rom_art(dev, directory, rows, budget=16):
    if not rows or budget<=0: return 0
    try:
        mapping=xml_cover_map(read_adb(dev,directory+'/gamelist.xml',MAX_XML))
        if not mapping or not dev.exists(directory+'/images','d'): return 0
    except Exception: return 0
    used=0
    for row in rows:
        name=mapping.get(row['fileName'])
        if not name: continue
        try:
            art=image_url(read_adb(dev,directory+'/images/'+name,MAX_IMAGE))
            if art:
                row.update(art=art,artSource='Local console artwork'); used+=1
                if used>=budget: break
        except Exception: continue
    return used

def sd_read(path, limit):
    from link import store_discovery
    if not store_discovery._plain(path,False) or not 0<path.lstat().st_size<=limit: return None
    with path.open('rb') as stream: data=stream.read(limit+1)
    return data if len(data)<=limit else None


def remote_read(client,path,limit):
    import stat
    info=client.lstat(path)
    if not stat.S_ISREG(info.st_mode) or not 0<info.st_size<=limit: return None
    with client.open(path,'rb') as stream: data=stream.read(limit+1)
    return data if len(data)<=limit else None


def tree_bytes(root, children, metadata, launcher, depth_limit=20, count_limit=20000, seconds=5):
    """Sum regular file bytes only, reject links/special/cross-device/oversized trees."""
    import stat,time
    start=time.monotonic(); total=0; count=0; stack=[(root,0),(launcher,0)]
    device=getattr(metadata(root),'st_dev',None)
    while stack:
        path,depth=stack.pop(); count+=1
        if count>count_limit or depth>depth_limit or time.monotonic()-start>seconds: raise ValueError('Inventory size limit')
        info=metadata(path)
        if getattr(info,'st_dev',None)!=device: raise ValueError('Mounted child')
        if stat.S_ISDIR(info.st_mode):
            for child in children(path):
                if len(stack)+count>count_limit: raise ValueError('Inventory size limit')
                stack.append((child,depth+1))
        elif stat.S_ISREG(info.st_mode): total+=info.st_size
        else: raise ValueError('Non-regular installed file')
    return total


def generic_port(row,ports,launcher,header,join,is_dir,read,children,metadata,artwork=True):
    package=marker(header,launcher)
    if not package: return
    folder=package[:-4]; root=join(ports,folder)
    try:
        if not is_dir(root): return
        manifest=read(join(root,'port.json'),MAX_MANIFEST)
        if not manifest or not is_owned(manifest,package,launcher,folder): return
    except Exception: return
    try: set_size(row,tree_bytes(root,children,metadata,join(ports,launcher)))
    except Exception: pass
    if artwork:
        try:
            art=image_url(read(join(root,'cover.png'),MAX_IMAGE))
            if art: row.update(art=art,artSource='Local console artwork')
        except Exception: pass


def sd_port(row,ports,launcher,header,artwork=True):
    from link import store_discovery
    generic_port(row,ports,launcher,header,lambda p,n:p/n,lambda p:store_discovery._plain(p,True),sd_read,lambda p:p.iterdir(),lambda p:p.lstat(),artwork)


def sftp_port(client,row,ports,launcher,header,artwork=True):
    import posixpath,stat
    from link import transport
    def children(path):
        for entry in client.listdir_iter(path,read_aheads=1):
            transport._component(entry.filename)
            yield posixpath.join(path,entry.filename)
    generic_port(row,ports,launcher,header,posixpath.join,lambda p:stat.S_ISDIR(client.lstat(p).st_mode),lambda p,limit:remote_read(client,p,limit),children,client.lstat,artwork)

def generic_rom_art(directory,rows,join,is_dir,read,budget=16):
    if not rows or budget<=0: return 0
    try:
        mapping=xml_cover_map(read(join(directory,'gamelist.xml'),MAX_XML))
        images=join(directory,'images')
        if not mapping or not is_dir(images): return 0
    except Exception: return 0
    used=0
    for row in rows:
        name=mapping.get(row['fileName'])
        if not name: continue
        try:
            art=image_url(read(join(images,name),MAX_IMAGE))
            if art:
                row.update(art=art,artSource='Local console artwork'); used+=1
                if used>=budget: break
        except Exception: continue
    return used


def sd_rom_art(directory,rows,budget=16):
    from link import store_discovery
    return generic_rom_art(directory,rows,lambda p,n:p/n,lambda p:store_discovery._plain(p,True),sd_read,budget)


def sftp_rom_art(client,directory,rows,budget=16):
    import posixpath,stat
    return generic_rom_art(directory,rows,posixpath.join,lambda p:stat.S_ISDIR(client.lstat(p).st_mode),lambda p,limit:remote_read(client,p,limit),budget)