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
    parser.feed(loader(f"{BASE}/roms/{platform}/"+("" if page==1 else f"page/{page}/")))
    entries=[]
    for item in list(parser.items.values())[:100]:
        canonical=item["canonicalPlatform"]
        entries.append(dict(item, id=f"rf:{canonical}:{item['slug']}", source="RomsFun",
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