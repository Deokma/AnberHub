"""RomsFun public HTML metadata adapter. No archive or download URL processing."""
from html.parser import HTMLParser
import re
from urllib.parse import urljoin
from urllib.request import build_opener, HTTPRedirectHandler, Request

BASE = "https://romsfun.com"
SLUG = r"[a-z0-9][a-z0-9_-]{0,100}"
PLATFORM = re.compile(re.escape(BASE) + r"/roms/(" + SLUG + r")/")
GAME = re.compile(re.escape(BASE) + r"/roms/(" + SLUG + r")/(" + SLUG + r")\.html")
COVER = re.compile(re.escape(BASE) + r"/wp-content/uploads/[0-9]{4}/[0-9]{2}/[A-Za-z0-9._%+()~-]+\.(?:png|jpe?g|webp)", re.I)
MAX_HTML = 2 * 1024 * 1024
# The public listings consistently paginate 12 actual result cards per page.
# This is not a guessed total: exact totals must come from the source heading.
PAGE_SIZE = 12
_COUNT = re.compile(r"\bROMs\s*\(\s*([0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)\s*\)\s*$", re.I)
_EMPTY = re.compile(r"no\s+(?:roms?|games?|posts?)\s+found[.!]?", re.I)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        raise ValueError("Unexpected catalog redirect")


def fetch(url):
    if url != BASE + "/roms/" and not re.fullmatch(re.escape(BASE)+r"/roms/"+SLUG+r"/(?:page/[1-9][0-9]{0,3}/)?",url):
        raise ValueError("Invalid metadata URL")
    request = Request(url, headers={"User-Agent": "AnberHub-Link/2", "Accept": "text/html"})
    with build_opener(NoRedirect()).open(request, timeout=15) as response:
        if response.headers.get_content_type() != "text/html":
            raise ValueError("Expected public HTML metadata")
        data = response.read(MAX_HTML + 1)
        if len(data) > MAX_HTML:
            raise ValueError("Catalog page too large")
        return data.decode("utf-8", "replace")


def _url(value):
    try:
        return urljoin(BASE, value or "")
    except (ValueError,TypeError):
        return ""


def _text(value):
    return " ".join((value or "").split())[:220]


def _cover(attrs):
    for key in ("src","data-src","data-lazy-src"):
        url = _url(attrs.get(key))
        if COVER.fullmatch(url):
            return url
    return ""


class Cards(HTMLParser):
    def __init__(self, mode, platform="", page=1):
        super().__init__(convert_charrefs=True)
        self.mode, self.platform, self.page = mode, platform, page
        self.current = None
        self.items = {}
        self.has_next = False
        self.total = None
        self.explicit_empty = False
        self._divs = []
        self._title_scope = False
        self._await_heading = False
        self._heading = None
        self._has_result_scope = False
        self._empty_text = []
        self._empty_text_size = 0
        self._result_items = {}
        self._legacy_items = {}

    @property
    def _inside_results(self):
        return bool(self._divs and self._divs[-1])

    def handle_starttag(self, tag, attrs):
        at = dict(attrs)
        classes = (at.get("class") or "").split()
        if self.mode == "games":
            if tag=="div":
                if at.get("id")=="roms":
                    self._await_heading=True
                if "rf-results" in classes:
                    self._has_result_scope=True
                self._divs.append(self._inside_results or "rf-results" in classes)
            elif tag=="h2" and self._await_heading:
                self._await_heading=False
                self._heading=[]
            elif tag in ("h3","h4") and self._inside_results:
                self._title_scope=("rf-li-title" in classes or "rf-xg-title" in classes)
        if tag == "a":
            href = _url(at.get("href"))
            self.current = None
            if self.mode=="games":
                next_url=f"{BASE}/roms/{self.platform}/page/{self.page+1}"
                if href in {next_url,next_url+"/",next_url+"#roms",next_url+"/#roms"}:
                    # Small listings use just a numbered link, not an ARIA Next arrow.
                    self.has_next = True
            if self.mode=="platforms" and (m := PLATFORM.fullmatch(href)):
                if "border" in classes:
                    self.current={"key":m[1],"slug":m[1],"info":href,"title":"","art":"","text":[],"scope":False}
            elif self.mode=="games" and (m := GAME.fullmatch(href)):
                # Public category slugs need not equal game URL slugs (Nintendo
                # 3DS -> /3ds, PS3 -> /playstation-3). Accept the canonical
                # category on the actual same-origin result card, not an
                # inferred replacement URL or featured links outside results.
                explicit_card="rf-li-th" in classes
                if self._inside_results or explicit_card:
                    self.current={"key":(m[1],m[2]),"canonicalPlatform":m[1],
                                  "slug":m[2],"info":href,"title":_text(at.get("title")),
                                  "art":"","text":[],"capture_text":self._title_scope,
                                  "scope":self._inside_results}
        elif tag=="img" and self.current:
            c=self.current
            if not c["title"]:
                c["title"]=_text(at.get("alt"))
            art=_cover(at)
            if art:
                c["art"]=art
            self._save_current()

    def handle_data(self,data):
        if self._heading is not None:
            self._heading.append(data)
        if self.current and self.current.get("capture_text"):
            self.current["text"].append(data)
        if self.mode=="games" and self._inside_results:
            if _EMPTY.fullmatch(" ".join(data.split())):
                self.explicit_empty=True
            if self._empty_text_size < 4096:
                chunk=data[:4096-self._empty_text_size]
                self._empty_text.append(chunk)
                self._empty_text_size+=len(chunk)

    def _save_current(self):
        c=self.current
        if not c or (not c["title"] and not c["art"]):
            return
        group=self.items if self.mode=="platforms" else self._result_items if c["scope"] else self._legacy_items
        item=group.setdefault(c["key"],{k:c[k] for k in ("slug","title","info","art")})
        if self.mode=="games":
            item["canonicalPlatform"]=c["canonicalPlatform"]
        if not item["title"] and c["title"]:
            item["title"]=c["title"]
        if not item["art"] and c["art"]:
            item["art"]=c["art"]
        # Exposed for compatibility with the earlier parser's diagnostic use.
        if self.mode=="games":
            self.items=self._result_items if self._has_result_scope else self._legacy_items

    def handle_endtag(self, tag):
        if tag=="a" and self.current:
            if not self.current["title"] and self.current.get("capture_text"):
                self.current["title"]=_text("".join(self.current["text"]))
            self._save_current()
            self.current=None
        elif tag=="h2" and self._heading is not None:
            heading=" ".join("".join(self._heading).split())
            m=_COUNT.search(heading)
            if m:
                count=int(m[1].replace(",",""))
                if count <= 100_000_000:
                    self.total=count
            elif _EMPTY.fullmatch(heading):
                self.explicit_empty=True
            self._heading=None
        elif tag in ("h3","h4"):
            self._title_scope=False
        elif tag=="div" and self._divs:
            self._divs.pop()

    def feed(self,data):
        super().feed(data)
        if self.mode=="games":
            chosen=self._result_items if self._has_result_scope else self._legacy_items
            self.items={key:item for key,item in chosen.items() if item["title"]}
            if not self.items and _EMPTY.fullmatch(" ".join("".join(self._empty_text).split())):
                self.explicit_empty=True
        else:
            self.items={key:item for key,item in self.items.items() if item["title"]}


def get_platforms(loader=fetch):
    parser=Cards("platforms")
    parser.feed(loader(BASE+"/roms/"))
    if not parser.items:
        raise ValueError("Platform list not recognized")
    return list(parser.items.values())[:128]


def get_games(platform, label, page=1, loader=fetch, *, include_counts=False):
    """Return (entries,has_next), or (entries,has_next,total,start,end).

    total is the exact platform count published in the listing heading or
    None. start/end are one-based actual result positions, or None when not
    verifiable (zero for a confirmed empty listing). Older callers retain the
    two-item return value.
    """
    if not re.fullmatch(SLUG,platform) or type(page) is not int or not 1<=page<=9999:
        raise ValueError("Invalid platform or page")
    parser=Cards("games", platform, page)
    html=loader(f"{BASE}/roms/{platform}/"+("" if page==1 else f"page/{page}/"))
    parser.feed(html)
    metadata=CardMetadata();metadata.feed(html)
    entries=[]
    for item in list(parser.items.values())[:100]:
        canonical=item["canonicalPlatform"]
        entry_id=f"rf:{canonical}:{item['slug']}"
        entries.append(dict(item, **metadata.items.get(entry_id,{}), id=entry_id, source="RomsFun",
            kind=label, status="Metadata only", compat="Not verified", size="-", package="",
            required="", downloadable=False, ready=False, bridge=False, color="#375b67"))
    total=parser.total
    start=end=None
    has_next=parser.has_next
    if not entries:
        if total!=0 and not parser.explicit_empty:
            raise ValueError("Game list not recognized")
        has_next=False
        start=end=0
        if total is None and page==1:
            total=0
    else:
        if total is not None and total<len(entries):
            total=None  # contradictory source heading; never claim an impossible global count
        if page==1:
            start,end=1,len(entries)
        elif total is not None:
            offset=(page-1)*PAGE_SIZE
            if len(entries)==min(PAGE_SIZE,max(0,total-offset)):
                start,end=offset+1,offset+len(entries)
    return (entries,has_next,total,start,end) if include_counts else (entries,has_next)

# The site's public game page uses /download/<game-slug>-<id> for an
# intermediate HTML metadata page. Never follow its actual file-result links.
_DETAIL = re.compile(re.escape(BASE) + r"/download/(" + SLUG + r")-([0-9]{1,12})")
_VOID = {"area","base","br","col","embed","hr","img","input","link","meta","param","source","track","wbr"}


class AvailabilityPage(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]
        self.unavailable=False
        self.detail_pages=set()
        self.normal_heading=False
        self.listed=False

    def handle_starttag(self,tag,attrs):
        at=dict(attrs)
        hidden=(bool(self.stack and self.stack[-1]["hidden"]) or tag in {"script","style","svg","head","template","noscript"}
                or "hidden" in at or at.get("aria-hidden")=="true"
                or "hidden" in (at.get("class") or "").split()
                or bool(re.search(r"(?:display\s*:\s*none|visibility\s*:\s*hidden)",at.get("style") or "",re.I)))
        if tag in _VOID:return
        if tag=="table":
            # Only the table following the exact download-list heading.
            table_scope=self.normal_heading and not hidden
            self.normal_heading=False
        else:table_scope=False
        self.stack.append(dict(tag=tag,hidden=hidden,text=[],
            href=at.get("href") or "",disabled="disabled" in at or at.get("aria-disabled")=="true",
            scope=table_scope,cells=[],linked=False,headers=False))

    def handle_data(self,data):
        if not self.stack or self.stack[-1]["hidden"]:return
        for n in self.stack:
            if n["tag"] in {"p","a","h2","h3","td","th"} and len(n["text"])<256:
                n["text"].append(data[:512])

    def handle_endtag(self,tag):
        idx=next((x for x in range(len(self.stack)-1,-1,-1) if self.stack[x]["tag"]==tag),None)
        if idx is None:return
        node=self.stack[idx]
        self.stack=self.stack[:idx]
        if node["hidden"]:return
        label=" ".join("".join(node["text"]).split())
        if tag=="p" and label.casefold() in {"sorry. content not available.","sorry. content not available"}:
            self.unavailable=True
        if tag in {"h2","h3"}:
            self.normal_heading=label.casefold()=="normal download links"
        if tag=="a" and not node["disabled"] and label:
            url=_url(node["href"])
            if label.casefold()=="download rom" and _DETAIL.fullmatch(url):
                self.detail_pages.add(url)
            # Merely detect a link in the filename column; do not retain its
            # target URL, follow it, or use it for an automatic downloader.
            elif node["href"] and not node["href"].startswith("#") and url.startswith("https://"):
                cell=next((n for n in reversed(self.stack) if n["tag"]=="td"),None)
                if cell is not None:cell["linked"]=True
        if tag in {"td","th"}:
            row=next((n for n in reversed(self.stack) if n["tag"]=="tr"),None)
            if row is not None:row["cells"].append((label,node["linked"]))
        if tag=="tr":
            table=next((n for n in reversed(self.stack) if n["tag"]=="table"),None)
            if not table or not table["scope"]:return
            cells=node["cells"]
            if [x[0].casefold() for x in cells]==["filename","type","size"]:
                table["headers"]=True
            elif (table["headers"] and len(cells)==3 and cells[0][0] and cells[0][1]
                  and cells[1][0] and re.fullmatch(r"[0-9]+(?:[.,][0-9]+)?\s*(?:B|KB|MB|GB|K|M|G)",cells[2][0],re.I)):
                self.listed=True


def fetch_availability_page(url):
    """Fetch only a verified public intermediary HTML page, never a file."""
    if not _DETAIL.fullmatch(url):
        raise ValueError("Invalid intermediate metadata URL")
    op=build_opener(NoRedirect())
    headers={"User-Agent":"AnberHub-Link/2","Accept":"text/html"}
    def verify(r):
        if r.headers.get_content_type()!="text/html" or r.headers.get("Content-Disposition"):
            raise ValueError("Expected HTML metadata, not attachment")
    with op.open(Request(url,headers=headers,method="HEAD"),timeout=10) as r:
        verify(r)
    with op.open(Request(url,headers=headers),timeout=10) as r:
        verify(r)
        data=r.read(MAX_HTML+1)
        if len(data)>MAX_HTML:
            raise ValueError("Metadata limit exceeded")
        return data.decode("utf-8","replace")


def source_availability(game_html, game_url="", loader=fetch_availability_page):
    """Source claim only: does not prove availability of any downloadable file."""
    page=AvailabilityPage();page.feed(game_html)
    if page.unavailable:return ("unavailable","explicit_unavailable")
    m=GAME.fullmatch(game_url)
    paths={url for url in page.detail_pages if m and _DETAIL.fullmatch(url)[1]==m[2]}
    if len(paths)!=1:return ("unknown","missing_verified_link")
    try:
        detail=AvailabilityPage();detail.feed(loader(next(iter(paths))))
    except Exception:
        return ("unknown","metadata_error")
    if detail.unavailable:return ("unavailable","explicit_unavailable")
    if detail.listed:return ("available","listed_links")
    return ("unknown","missing_verified_link")


class CardMetadata(HTMLParser):
    """Only explicit genre/type labels from the same public result card."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack=[]
        self.items={}

    def handle_starttag(self,tag,attrs):
        at=dict(attrs);classes=set((at.get("class") or "").split())
        if tag in _VOID:return
        inside=bool(self.stack and self.stack[-1]["inside"]) or "rf-results" in classes
        hidden=bool(self.stack and self.stack[-1]["hidden"]) or tag in {"script","style","svg","template","noscript"}
        card=tag=="div" and inside and "rf-li" in classes and not hidden
        node=dict(tag=tag,inside=inside,hidden=hidden,card=card,genre="rf-li-genre" in classes,
                  capture="",text=[],id="",genres=[],romType="")
        if tag=="a" and inside and not hidden:
            parent=next((x for x in reversed(self.stack) if x["card"]),None)
            if parent is not None:
                m=GAME.fullmatch(_url(at.get("href")))
                if m and ("rf-li-th" in classes):
                    parent["id"]=f"rf:{m[1]}:{m[2]}"
                if "rf-type-chip" in classes:
                    node["capture"]="romType"
                elif any(x["genre"] for x in self.stack):
                    node["capture"]="genres"
        self.stack.append(node)

    def handle_data(self,data):
        if self.stack and not self.stack[-1]["hidden"]:
            for node in self.stack:
                if node["capture"] and len(node["text"])<16:
                    node["text"].append(data[:100])

    def handle_endtag(self,tag):
        idx=next((i for i in range(len(self.stack)-1,-1,-1) if self.stack[i]["tag"]==tag),None)
        if idx is None:return
        node=self.stack[idx];self.stack=self.stack[:idx]
        if node["hidden"]:return
        if node["capture"]:
            parent=next((x for x in reversed(self.stack) if x["card"]),None)
            label=_text("".join(node["text"]))[:100]
            if parent is not None and label:
                if node["capture"]=="romType":parent["romType"]=label
                elif label not in parent["genres"] and len(parent["genres"])<16:parent["genres"].append(label)
        if node["card"] and node["id"]:
            self.items[node["id"]]={k:node[k] for k in ("genres","romType") if node[k]}
