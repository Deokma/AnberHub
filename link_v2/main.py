"""AnberHub Link 2.0 — separate, read-only UI prototype."""
import argparse
import json
import sys
from pathlib import Path
from PySide6.QtCore import QObject, QUrl, Slot, QTimer, Qt, QPoint, QPointF
from PySide6.QtGui import QGuiApplication, QImage, QPainter, QColor, QFont
from PySide6.QtQml import QQmlApplicationEngine, QQmlExpression, QQmlEngine
from PySide6.QtQuick import QQuickWindow, QQuickItem
from PySide6.QtTest import QTest
from PySide6.QtQuickControls2 import QQuickStyle

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from link.recipes import RECIPES
from link_v2.services import Services, ArtworkNetworkFactory, cover_url
from link_v2.packages import PackageQueue, package_from
from link_v2.details import Details
from link_v2.watchlist import Watchlist
from link_v2.rom_workflow import RomWorkflow
from link_v2.catalog_filters import groups as filter_groups, filtered as filter_entries
RECIPE_IDS = {
    "pm:fallout1.zip", "pm:fallout2.zip", "pm:sonic.mania.zip",
    "pm:devilutionx.zip", "pm:stardewvalleymainline.zip",
    "pm:duke.nukem.3d.zip", "pm:riddledcorpses.zip",
}
COLORS = ["#375b67", "#5f475e", "#475979", "#3b6654", "#745542"]

class Catalog(QObject):
    def __init__(self, preview=True):
        super().__init__()
        self.entries = []
        raw = json.loads((ROOT / "docs" / "catalog.json").read_text(encoding="utf-8"))
        self.raw_entries = raw["entries"]
        for e in self.raw_entries:
            package = str(e.get("package", ""))
            stem = Path(package).stem
            art = ROOT / "link" / "artwork" / (stem + ".png")
            if not art.is_file():
                art = ROOT / "docs" / "covers" / (stem + ".webp")
            size = e.get("size") or 0
            kind = str(e.get("kind", ""))
            source = str(e.get("source", "Other"))
            self.entries.append({
                "id": e["id"], "title": e["title"], "source": source, "kind": kind, "downloadable": package_from(e) is not None, "canStage": source=="PortMaster" and e.get("compatible")=="RG40XX H / muOS" and isinstance(size,int) and size<=4*1024**3 and package_from(e) is not None,
                "package": package, "info": str(e.get("info") or ""),
                "required": ", ".join((*RECIPES[e["id"]].required_files, *RECIPES[e["id"]].required_dirs)) if e["id"] in RECIPES else "",
                "status": e.get("status", ""), "compat": e.get("compatible", ""),
                "size": f"{size / 1048576:.1f} MB" if isinstance(size, (int, float)) and size > 0 else "—",
                "art": QUrl.fromLocalFile(str(art)).toString() if art.is_file() else ("" if preview else cover_url(e)),
                "ready": kind.casefold() == "ready to run",
                "bridge": e["id"] in RECIPE_IDS,
                "color": COLORS[sum(map(ord, e["id"])) % len(COLORS)],
            })
        self.entries.sort(key=lambda e: (not bool(e["art"]), e["title"].casefold()))

    @Slot(str, str, bool, int, result="QVariantMap")
    def catalog(self, source, query, ready_only, limit):
        query = query.strip().casefold()
        results = [e for e in self.entries if
                   (source == "Все" or
                    (source == "By Developer" and e["source"] == "Deokma") or
                    source == e["source"])
                   and (not query or query in e["title"].casefold())
                   and (not ready_only or e["ready"])]
        return {"items": results[:max(1, min(limit, 200))], "total": len(results)}

    @Slot(str,"QVariantList","QVariantMap",result="QVariantList")
    def filterGroups(self,source,entries,availability):
        static=[] if source=="RomsFun" or source=="By Developer" else self.entries
        return filter_groups(source,[*static,*entries],availability)

    @Slot("QVariantList","QVariantList","QVariantMap",result="QVariantList")
    def filterEntries(self,entries,selectedKeys,availability):
        return filter_entries(entries,selectedKeys,availability)

    @Slot(str,str,"QVariantList","QVariantMap",int,"QVariantList",result="QVariantMap")
    def filteredCatalog(self,source,query,selectedKeys,availability,limit,extraRows):
        query=query.strip().casefold()
        combined=source in ("Все","All","")
        candidates=[e for e in self.entries if
            combined or (source=="By Developer" and e["source"]=="Deokma") or source==e["source"]]
        if combined:
            seen={e["id"] for e in candidates}
            for row in extraRows:
                if row.get("source")=="RomsFun" and row.get("id") not in seen:
                    seen.add(row["id"]);candidates.append(row)
        candidates=[e for e in candidates if not query or query in e.get("title","").casefold()]
        results=filter_entries(candidates,[] if source=="By Developer" else selectedKeys,availability)
        return {"items":results[:max(1,min(limit,200))],"total":len(results)}

    @Slot(str, result="QVariantMap")
    def entryById(self, game_id):
        return next((dict(entry) for entry in self.entries if entry["id"] == game_id), {})

    @Slot("QVariantList", result="QVariantList")
    def cachedLibrary(self, ids):
        wanted=set(ids)
        return [dict(e, demoSize=e["size"], updateAvailable=False, pcCached=True)
                for e in self.entries if e["id"] in wanted]

    @Slot(result="QVariantList")
    def demoLibrary(self):
        # Fictional installations for the offline UI only. Never read or modify the console.
        specs = (("DevilutionX", "620 MB", False), ("Duke Nukem 3D", "94 MB", True),
                 ("Everlasting Summer", "920 MB", False), ("Fallout 1", "770 MB", False),
                 ("Sonic Mania", "230 MB", False), ("Stardew Valley", "620 MB", True))
        by_title = {e["title"].casefold(): e for e in self.entries}
        return [dict(by_title[title.casefold()], demoSize=size, updateAvailable=update)
                for title,size,update in specs if title.casefold() in by_title]

    @Slot(result="QVariantList")
    def recipes(self):
        return [dict(e, originalTitle=RECIPES[e["id"]].source_names[0], requiredPathCount=len(RECIPES[e["id"]].required_files)+len(RECIPES[e["id"]].required_dirs)) for e in self.entries if e["bridge"]]

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("--screenshot", type=Path)
    args = parser.parse_args()
    app = QGuiApplication([sys.argv[0]])
    QQuickStyle.setStyle("Basic")
    app.setOrganizationName("AnberHubTest" if args.self_test else "AnberHub")
    app.setApplicationName("AnberHub Link 2.0")
    backend = Catalog(preview=args.self_test)
    services = Services(backend.entries, preview=args.self_test)
    packages = PackageQueue(backend.raw_entries, preview=args.self_test)
    details = Details(preview=args.self_test)
    watchlist = Watchlist(backend.entries)
    romWorkflow = RomWorkflow(preview=args.self_test)
    engine = QQmlApplicationEngine()
    factory = ArtworkNetworkFactory()
    if not args.self_test:
        engine.setNetworkAccessManagerFactory(factory)
    engine.rootContext().setContextProperty("services", services)
    engine.rootContext().setContextProperty("packages", packages)
    engine.rootContext().setContextProperty("details",details)
    engine.rootContext().setContextProperty("watchlist",watchlist)
    engine.rootContext().setContextProperty("romWorkflow",romWorkflow)
    engine.rootContext().setContextProperty("backend", backend)
    engine.load(QUrl.fromLocalFile(str(Path(__file__).with_name("Main.qml"))))
    if not engine.rootObjects():
        return 2
    root = engine.rootObjects()[0]
    if args.self_test:
        def verify():
            try:
                assert backend.catalog("PortMaster", "", False, 32)["total"] > 1000
                assert len(backend.recipes()) == 7
                assert backend.catalog("PortMaster", "Fallout 2", False, 40)["total"] >= 1
                for page in ("device", "library", "downloads", "steam", "settings", "market"):
                    root.setProperty("page", page)
                    app.processEvents()
                if args.screenshot:
                    image = root.grabWindow() if isinstance(root, QQuickWindow) else root.screen().grabWindow(root.winId())
                    assert not image.isNull() and image.save(str(args.screenshot))
                # Click the actual QML card, then its dialog button.
                first = backend.catalog("Все", "", False, 32)["items"][0]
                def visual_find(item, name):
                    if item.objectName() == name:
                        return item
                    for child in item.childItems():
                        found = visual_find(child, name)
                        if found is not None:
                            return found
                    return None
                card = visual_find(root.contentItem(), "catalogCard_" + first["id"])
                assert card is not None, "Missing catalog card"
                def click(item):
                    point = item.mapToScene(QPointF(item.width()/2, item.height()/2)).toPoint()
                    QTest.mouseMove(root, point)
                    QTest.qWait(180)
                    QTest.mouseClick(root, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
                    QTest.qWait(360)
                # Confirm the real sidebar control animates to zero width and restores.
                sidebar = visual_find(root.contentItem(), "mainSidebar")
                toggle = visual_find(root.contentItem(), "sidebarToggle")
                assert sidebar is not None and toggle is not None
                if root.property("sidebarHidden"):
                    root.setProperty("sidebarHidden", False)
                QTest.qWait(400)
                icon = visual_find(root.contentItem(), "navIcon_market")
                assert icon is not None and icon.property("iconLoaded"), "SVG icon not loaded"
                assert sidebar.width() > 200
                animated_icon = visual_find(root.contentItem(), "animatedSidebarIcon")
                assert animated_icon is not None and animated_icon.property("collapseProgress") < 0.01
                point = toggle.mapToScene(QPointF(toggle.width()/2, toggle.height()/2)).toPoint()
                QTest.mouseMove(root, point)
                QTest.qWait(150)
                QTest.mouseClick(root, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
                samples = []
                for _ in range(12):
                    QTest.qWait(25)
                    progress = animated_icon.property("collapseProgress")
                    samples.append((progress, root.property("sidebarWidth")))
                    if 0.1 < progress < 0.9:
                        break
                assert 0.05 < progress < 0.95 and abs(progress-(1-root.property("sidebarWidth")/218)) < 0.02, f"Sidebar icon not animated: {samples}; hidden={root.property('sidebarHidden')}"
                if args.screenshot:
                    assert root.grabWindow().save(str(args.screenshot.with_name(args.screenshot.stem+"-sidebar-mid"+args.screenshot.suffix)))
                QTest.qWait(360)
                assert animated_icon.property("collapseProgress") > 0.99
                assert root.property("sidebarHidden") and sidebar.width() < 2, f"Sidebar did not collapse (hidden={root.property('sidebarHidden')}, width={sidebar.width()})"
                if args.screenshot:
                    path = args.screenshot.with_name(args.screenshot.stem + "-collapsed" + args.screenshot.suffix)
                    assert root.grabWindow().save(str(path))
                root.setProperty("page", "downloads")
                QTest.qWait(400)
                assert sidebar.width()>200 and not toggle.isVisible(), "Sidebar can be hidden on downloads"
                root.setProperty("page", "market")
                QTest.qWait(400)
                assert sidebar.width()<2 and toggle.isVisible(), "Hidden preference did not restore in marketplace"
                click(toggle)
                QTest.qWait(160)
                assert not root.property("sidebarHidden") and sidebar.width() > 200, "Sidebar did not expand"
                # Filter switches are rendered through the same transition as the grid.
                def toggle_ready_filter():
                    filter_button=visual_find(root.contentItem(),"catalogFilterButton")
                    assert filter_button is not None and filter_button.isVisible()
                    click(filter_button)
                    option=visual_find(root.contentItem(),"catalogFilter_status|PortMaster|ready to run")
                    assert option is not None and option.isVisible()
                    click(option)
                    click(filter_button)
                    QTest.qWait(450)
                toggle_ready_filter()
                keys=root.property("catalogFilterKeys");assert "status|PortMaster|ready to run" in (keys.toVariant() if hasattr(keys,"toVariant") else keys)
                toggle_ready_filter()
                keys=root.property("catalogFilterKeys");assert not (keys.toVariant() if hasattr(keys,"toVariant") else keys)
                badge = visual_find(root.contentItem(), "downloadBadge")
                assert badge is not None and not badge.isVisible(), "Zero-count badge should be hidden"

                # Exercise every source tab, including rapid changes and repeated active clicks.
                grid = visual_find(root.contentItem(), "marketGrid")
                all_source = root.property("source")
                def source_click(index):
                    button = visual_find(root.contentItem(), f"marketSource_{index}")
                    assert button is not None
                    point = button.mapToScene(QPointF(button.width()/2, button.height()/2)).toPoint()
                    QTest.mouseMove(root,point)
                    QTest.qWait(25)
                    QTest.mouseClick(root, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
                    return button.property("text")
                for index in (1, 2, 3, 4, 0):
                    label = source_click(index)
                    QTest.qWait(85)
                    assert grid.property("opacity") < 0.97, f"No fade for source {label}"
                    QTest.qWait(370)
                    assert root.property("source")==label and abs(grid.property("opacity")-1.0)<0.02, f"Source animation did not settle: {label}"
                assert root.property("source")==all_source
                source_click(1); QTest.qWait(40); source_click(3); QTest.qWait(40); label=source_click(2)
                QTest.qWait(460)
                assert root.property("source")==label and abs(grid.property("opacity")-1.0)<0.02, "Rapid source selection lost latest choice"
                source_click(2); QTest.qWait(75)
                assert abs(grid.property("opacity")-1.0)<0.02, "Active source click restarted animation"
                source_click(0); QTest.qWait(460)
                assert root.property("source")==all_source
                repeater = root.findChild(QObject, "marketCards")
                assert repeater is not None and repeater.property("count")==40 and root.property("limit")==40, "Expected 40 initially loaded cards"
                # Validate each switch against actual controls and visual geometry.
                for mode in (1, 2, 8, 4):
                    selector = visual_find(root.contentItem(), f"gridMode_{mode}")
                    assert selector is not None, f"Missing grid selector {mode}"
                    click(selector)
                    QTest.qWait(150)
                    grid = visual_find(root.contentItem(), "marketGrid")
                    assert root.property("gridMode") == mode and grid.property("columns") == mode, f"mode {mode}, root {root.property('gridMode')}, columns {grid.property('columns')}, visible {selector.isVisible()}"
                    cards = [visual_find(root.contentItem(), "catalogCard_" + x["id"])
                             for x in backend.catalog("Все", "", False, mode+1)["items"]]
                    assert len(cards) >= mode + 1 and all(c is not None and c.width() > 0 for c in cards)
                    assert cards[0].property("color").alphaF() < 0.4, "Card background is not translucent"
                    assert all(abs(c.y()-cards[0].y()) < 2 for c in cards[:mode])
                    assert cards[mode].y() > cards[0].y(), f"Incorrect wrapping in mode {mode}"
                    if mode == 8:
                        all_entries = backend.catalog(all_source, "", False, 40)["items"]
                        all_cards = [visual_find(root.contentItem(), "catalogCard_" + x["id"]) for x in all_entries]
                        assert len(all_cards)==40 and all(c is not None for c in all_cards)
                        assert len({round(c.y()) for c in all_cards}) == 5
                        assert all(sum(abs(c.y()-row.y())<2 for c in all_cards)==8 for row in all_cards[::8]), "8-wide grid has an incomplete initial row"
                    if args.screenshot:
                        path = args.screenshot.with_name(args.screenshot.stem + f"-{mode}" + args.screenshot.suffix)
                        image = root.grabWindow()
                        assert not image.isNull() and image.save(str(path))
                card = visual_find(root.contentItem(), "catalogCard_" + first["id"])
                assert card is not None
                click(card)

                assert root.property("page") == "port", "Port did not open as an internal page"
                assert root.findChild(QObject, "detailsDialog") is None, "Old modal still exists"
                port_page = visual_find(root.contentItem(), "portPage")
                assert port_page is not None and port_page.isVisible()
                dashboard_left = visual_find(root.contentItem(), "dashboardLeft")
                dashboard_right = visual_find(root.contentItem(), "dashboardRight")
                assert dashboard_left.width()>300 and 220<dashboard_right.width()<=310, "Dashboard panel sizing failed"
                for key, name in (("requirements", "portRequirementsContent"), ("files", "portFilesContent"), ("overview", "portOverviewContent")):
                    tab = visual_find(root.contentItem(), "portTab_" + key)
                    assert tab is not None, f"Missing port tab {key}"
                    click(tab)
                    tab_content = visual_find(root.contentItem(), name)
                    assert port_page.property("activeTab") == key and tab_content.isVisible(), f"Port tab {key} did not switch"
                    lower_left = visual_find(root.contentItem(), "portDetailsLeft")
                    lower_right = visual_find(root.contentItem(), "portDetailsRight")
                    assert lower_left and lower_right and abs(lower_left.height()-lower_right.height()) < 1, "Lower panels have different heights"
                    if args.screenshot and key != "overview":
                        path = args.screenshot.with_name(args.screenshot.stem + "-" + key + args.screenshot.suffix)
                        assert root.grabWindow().save(str(path))

                if args.screenshot:
                    QTest.qWait(320)
                    path = args.screenshot.with_name(args.screenshot.stem + "-port" + args.screenshot.suffix)
                    assert root.grabWindow().save(str(path))
                if args.screenshot:
                    game = next((e for e in backend.entries if e["title"].casefold()=="everlasting summer"), first)
                    root.setProperty("selected", game)
                    QTest.qWait(180)
                    click(visual_find(root.contentItem(), "portTab_files"))
                    QTest.mouseMove(root, QPoint(240, 90))
                    original_layout = root.property("portDetailsLayout")
                    crops = []
                    dashboard = visual_find(root.contentItem(), "dashboardColumns")
                    for style, label in (("separate", "01 / ALIGNED PANELS"), ("merged", "02 / UNIFIED PANEL")):
                        root.setProperty("portDetailsLayout", style)
                        QTest.qWait(220)
                        left = visual_find(root.contentItem(), "portDetailsLeft")
                        right = visual_find(root.contentItem(), "portDetailsRight")
                        merged = visual_find(root.contentItem(), "mergedPortDetails")
                        assert abs(left.height()-right.height())<1 and merged.isVisible()==(style=="merged")
                        snap=root.grabWindow()
                        origin=left.mapToScene(QPointF(0,0))
                        ratio=snap.width()/root.width()
                        crop=snap.copy(round(origin.x()*ratio),round(origin.y()*ratio),round(dashboard.width()*ratio),round(left.height()*ratio))
                        assert not crop.isNull()
                        crops.append((label,crop))
                    root.setProperty("portDetailsLayout", original_layout)
                    root.setProperty("selected", first)
                    QTest.qWait(180)
                    pad=18; label_h=37
                    bw=crops[0][1].width(); bh=max(c.height() for _,c in crops)
                    board=QImage(bw+2*pad,len(crops)*(label_h+bh+pad)+pad,QImage.Format.Format_ARGB32_Premultiplied)
                    board.fill(QColor("#10141c"))
                    painter=QPainter(board)
                    f=QFont("Segoe UI"); f.setPixelSize(16); f.setWeight(QFont.Weight.DemiBold)
                    painter.setFont(f); painter.setPen(QColor("#b2c5cf"))
                    for idx,(label,crop) in enumerate(crops):
                        y=pad+idx*(label_h+bh+pad)
                        painter.drawText(pad,y+23,label); painter.drawImage(pad,y+label_h,crop)
                    painter.end()
                    assert board.save(str(args.screenshot.with_name("link-port-panel-options.png")))
                back = visual_find(root.contentItem(), "portBackButton")
                assert back is not None
                click(back)
                assert root.property("page") == "market" and root.property("gridMode") == 4, "Back navigation lost state"
                # Background lives in ScrollView.background, not the scrolling grid.
                ambient = visual_find(root.contentItem(), "ambientBackdrop")
                scroll_view = visual_find(root.contentItem(), "marketScroll")
                assert ambient is not None and scroll_view is not None
                flickable = scroll_view.property("contentItem")
                assert flickable is not None
                QTest.qWait(300)
                origin = ambient.mapToScene(QPointF(0, 0))
                flickable.setProperty("contentY", 700.0)
                QTest.qWait(320)
                assert flickable.property("contentY") > 400, "Scroll did not move"
                assert (ambient.mapToScene(QPointF(0, 0))-origin).manhattanLength() < 1.0, f"Background moved with the catalog: {origin} -> {ambient.mapToScene(QPointF(0,0))}"
                if args.screenshot:
                    path = args.screenshot.with_name(args.screenshot.stem + "-scroll" + args.screenshot.suffix)
                    assert root.grabWindow().save(str(path))
                flickable.setProperty("contentY", 0.0)
                QTest.qWait(320)
                selector = visual_find(root.contentItem(), "gridMode_8")
                assert selector is not None and selector.property("text") == "", "Grid selector is not icon only"
                tip = selector.findChild(QObject, "gridTip_8")
                assert tip is not None and tip.property("text") and tip.property("delay")==1100, "Missing delayed hover tooltip"
                arrow = visual_find(root.contentItem(), "heroBridgeArrow")
                assert arrow is not None and arrow.property("iconLoaded"), "Steam Bridge SVG arrow failed to load"
                QTest.mouseMove(root, QPoint(240, 90))
                root.contentItem().forceActiveFocus()
                flickable.setProperty("contentY", 0.0)
                QTest.qWait(180)
                point = selector.mapToScene(QPointF(selector.width()/2, selector.height()/2)).toPoint()
                QTest.mouseMove(root, point)
                QTest.qWait(900)
                assert not tip.property("visible"), "Tooltip appears too early"
                QTest.qWait(450)
                assert tip.property("visible"), f"Hover tooltip did not appear (hovered={selector.property('hovered')}, point={point}, y={flickable.property('contentY')})"
                if args.screenshot:
                    path = args.screenshot.with_name(args.screenshot.stem + "-tooltip" + args.screenshot.suffix)
                    assert root.grabWindow().save(str(path))
                QTest.mouseMove(root, QPoint(240, 90))
                QTest.qWait(320)
                # Reproduce the reported sparse eight-column search result.
                selector = visual_find(root.contentItem(), "gridMode_8")
                click(selector); QTest.qWait(160)
                toggle_ready_filter()
                search = visual_find(root.contentItem(), "marketSearch")
                assert search is not None
                search.setProperty("text", "orb")
                QTest.qWait(180)
                matches = backend.catalog("Все", "orb", True, 40)["items"]
                assert len(matches) == 1, "Expected one catalog match for regression"
                only = visual_find(root.contentItem(), "catalogCard_" + matches[0]["id"])
                grid = visual_find(root.contentItem(), "marketGrid")
                expected_width = (grid.width()-7*grid.property("columnSpacing"))/8
                assert only is not None and abs(only.width()-expected_width)<2, "Single result expanded beyond one column"
                if args.screenshot:
                    path = args.screenshot.with_name(args.screenshot.stem + "-sparse" + args.screenshot.suffix)
                    assert root.grabWindow().save(str(path))
                search.setProperty("text", "")
                toggle_ready_filter()
                selector4 = visual_find(root.contentItem(), "gridMode_4")
                click(selector4); QTest.qWait(220)
                point = selector4.mapToScene(QPointF(selector4.width()/2, selector4.height()/2)).toPoint()
                QTest.mouseClick(root, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
                QTest.qWait(55)
                assert abs(grid.property("opacity")-1.0)<0.02 and root.property("gridMode")==4, "Clicking active mode restarted transition"
                QTest.qWait(160)
                if args.screenshot:
                    QTest.mouseMove(root, QPoint(240, 90))
                    QTest.qWait(240)
                    for style in ("graphite", "slate", "mist"):
                        root.setProperty("backdropStyle", style)
                        QTest.qWait(180)
                        path = args.screenshot.with_name(args.screenshot.stem + "-" + style + args.screenshot.suffix)
                        assert root.grabWindow().save(str(path))
                    root.setProperty("backdropStyle", "graphite")
                    QTest.qWait(180)
                    hero = visual_find(root.contentItem(), "marketHero")
                    assert hero is not None
                    crops = []
                    chosen_texture = root.property("bannerTexture")
                    for pattern, label in (("mixed-spaced", "01 /  SPACED  -  74 px spacing / 21 px icons"),
                                           ("mixed-large", "02 /  LARGE  -  59 px spacing / 26 px icons"),
                                           ("mixed-balanced", "03 /  BALANCED  -  74 px spacing / 26 px icons")):
                        root.setProperty("bannerTexture", pattern)
                        QTest.qWait(220)
                        snap = root.grabWindow()
                        origin = hero.mapToScene(QPointF(0,0))
                        ratio = snap.width()/root.width()
                        crop = snap.copy(round(origin.x()*ratio),round(origin.y()*ratio),round(hero.width()*ratio),round(hero.height()*ratio))
                        assert not crop.isNull()
                        crops.append((label, crop))
                    root.setProperty("bannerTexture", chosen_texture)
                    QTest.qWait(120)
                    pad=18; label_h=37
                    bw=crops[0][1].width()
                    bh=crops[0][1].height()
                    board=QImage(bw+pad*2, len(crops)*(label_h+bh+pad)+pad, QImage.Format.Format_ARGB32_Premultiplied)
                    board.fill(QColor("#10141c"))
                    painter=QPainter(board)
                    f=QFont("Segoe UI"); f.setPixelSize(16); f.setWeight(QFont.Weight.DemiBold)
                    painter.setFont(f); painter.setPen(QColor("#b2c5cf"))
                    for idx, (label, crop) in enumerate(crops):
                        y=pad+idx*(label_h+bh+pad)
                        painter.drawText(pad,y+23,label)
                        painter.drawImage(pad,y+label_h,crop)
                    painter.end()
                    board_path=args.screenshot.with_name("link-banner-mixed-options.png")
                    assert board.save(str(board_path))

                card = visual_find(root.contentItem(), "catalogCard_" + first["id"])
                assert card is not None
                click(card)
                assert root.property("page") == "port"
                btn = visual_find(root.contentItem(), "queueDemoButton")
                assert btn is not None, "Missing demo queue action"
                root.requestActivate()
                scroll_view.property("contentItem").setProperty("contentY",0.0)
                QTest.qWait(260)
                click(btn)
                if root.property("queuedCount")==0:
                    root.requestActivate();QTest.qWait(200);click(btn)
                assert root.property("page") == "port" and root.property("queuedCount") == 1 and root.property("selectedJobState")=="queued", "Queue action navigated away or did not add"
                badge = visual_find(root.contentItem(), "downloadBadge")
                badge_label = visual_find(root.contentItem(), "downloadBadgeLabel")
                flight=visual_find(root.contentItem(),"queueFlightOverlay")
                dot=visual_find(root.contentItem(),"queueFlightDot")
                assert flight and dot and flight.property("inTransit") and dot.isVisible(), "No fly-to-queue animation"
                assert not badge.isVisible() and root.property("displayedQueueCount")==0, "Badge updated before arrival"
                assert 0<flight.property("progress")<1
                if args.screenshot:
                    assert root.grabWindow().save(str(args.screenshot.with_name(args.screenshot.stem+"-flight-mid"+args.screenshot.suffix)))
                QTest.qWait(260)
                assert badge.isVisible() and badge_label.property("text") == "1", "Download badge not updated at landing"
                assert flight.property("landing") or not flight.property("inTransit")
                if args.screenshot and flight.property("landing"):
                    assert root.grabWindow().save(str(args.screenshot.with_name(args.screenshot.stem+"-flight-arrival"+args.screenshot.suffix)))
                QTest.qWait(210)
                assert not flight.property("inTransit") and not flight.property("landing"), "Flight did not settle"
                if args.screenshot:
                    assert root.grabWindow().save(str(args.screenshot.with_name(args.screenshot.stem+"-port-queued"+args.screenshot.suffix)))
                # The offline prototype has no transfer worker, so inject a state only in this test.
                def fixture_progress(game_id,state,percent):
                    expression=QQmlExpression(QQmlEngine.contextForObject(root),root,"setJobProgress("+json.dumps(game_id)+","+json.dumps(state)+","+str(percent)+")")
                    expression.evaluate()
                    assert not expression.hasError(), expression.error().toString()
                    QTest.qWait(260)
                fixture_progress(first["id"],"downloading",42)
                assert root.property("selectedJobState")=="downloading" and root.property("selectedJobProgress")==42
                bar = visual_find(root.contentItem(),"portTransferProgress")
                assert bar.isVisible() and bar.property("percent")==42
                assert "42%" in visual_find(root.contentItem(),"portTransferStatus").property("text")
                if args.screenshot:
                    assert root.grabWindow().save(str(args.screenshot.with_name(args.screenshot.stem+"-port-active"+args.screenshot.suffix)))
                click(btn)
                assert root.property("page")=="port" and root.property("queuedCount")==0 and not badge.isVisible(), "Cancel active transfer on port failed"
                click(btn)
                assert root.property("page")=="port" and root.property("selectedJobState")=="queued"
                click(btn)
                assert root.property("page")=="port" and root.property("queuedCount")==0 and not flight.property("inTransit") and not badge.isVisible(), "Cancel waiting task on port failed"
                click(btn)
                assert root.property("queuedCount")==1
                # Populate the actual demo queue using the same two ports shown in the report.
                for title in ("Duke Nukem 3D", "Everlasting Summer"):
                    game = next(e for e in backend.entries if e["title"].casefold()==title.casefold())
                    root.setProperty("selected",game)
                    root.setProperty("page","port")
                    QTest.qWait(400)
                    click(visual_find(root.contentItem(),"queueDemoButton"))
                QTest.qWait(480)
                assert root.property("page")=="port" and root.property("queuedCount")==3 and badge_label.property("text")=="3"
                fixture_progress(first["id"],"downloading",42)
                click(visual_find(root.contentItem(),"downloadHeaderButton"))
                assert root.property("page")=="downloads"
                assert visual_find(root.contentItem(),"queueProgress_0").property("percent")==42
                highlight=visual_find(root.contentItem(),"queueHoverHighlight_0")
                row=visual_find(root.contentItem(),"queueRow_0")
                action=visual_find(root.contentItem(),"queueRemove_0")
                QTest.mouseMove(root,QPoint(240,90));QTest.qWait(240)
                assert highlight.property("opacity")<0.05, "Hover highlight did not clear"
                point=row.mapToScene(QPointF(40,row.height()/2)).toPoint()
                QTest.mouseMove(root,point);QTest.qWait(80)
                assert 0.02<highlight.property("opacity")<0.99, "Hover highlight has no gradual transition"
                QTest.qWait(200)
                assert highlight.property("opacity")>0.95
                QTest.mouseMove(root,action.mapToScene(QPointF(action.width()/2,action.height()/2)).toPoint())
                QTest.qWait(220)
                assert highlight.property("opacity")>0.95, "Hover flickers over action button"
                QTest.mouseMove(root,QPoint(240,90));QTest.qWait(240)
                assert highlight.property("opacity")<0.05, "Hover highlight did not fade out"
                if args.screenshot:
                    assert root.grabWindow().save(str(args.screenshot.with_name(args.screenshot.stem+"-queue-active"+args.screenshot.suffix)))
                fixture_progress(first["id"],"queued",0)
                if args.screenshot:
                    assert root.grabWindow().save(str(args.screenshot.with_name(args.screenshot.stem+"-queue"+args.screenshot.suffix)))
                assert badge.property("z")>0
                page = visual_find(root.contentItem(),"downloadsPage")
                original_style = root.property("downloadsLayout")
                crops=[]
                for style,label in (("unified","01 / UNIFIED LIST"),("table","02 / COMPACT TABLE"),("artwork","03 / ARTWORK QUEUE")):
                    root.setProperty("downloadsLayout",style)
                    QTest.mouseMove(root,QPoint(240,90)); QTest.qWait(260)
                    controls=[visual_find(root.contentItem(),"queueRemove_"+str(i)) for i in range(3)]
                    sizes=[visual_find(root.contentItem(),"queueSize_"+str(i)) for i in range(3)]
                    xs=[c.mapToScene(QPointF(0,0)).x() for c in controls]
                    sx=[c.mapToScene(QPointF(0,0)).x() for c in sizes]
                    assert max(xs)-min(xs)<1 and max(sx)-min(sx)<1, f"Queue columns not aligned in {style}"
                    if args.screenshot:
                        snap=root.grabWindow(); ratio=snap.width()/root.width()
                        origin=page.mapToScene(QPointF(0,0))
                        crop=snap.copy(round(origin.x()*ratio),round(origin.y()*ratio),round(page.width()*ratio),round(page.height()*ratio))
                        assert not crop.isNull()
                        crops.append((label,crop))
                if args.screenshot:
                    pad=18; label_h=37
                    bw=max(c.width() for _,c in crops)
                    bh=sum(c.height()+pad+label_h for _,c in crops)+pad
                    board=QImage(bw+2*pad,bh,QImage.Format.Format_ARGB32_Premultiplied)
                    board.fill(QColor("#10141c"))
                    painter=QPainter(board)
                    f=QFont("Segoe UI"); f.setPixelSize(16); f.setWeight(QFont.Weight.DemiBold)
                    painter.setFont(f); painter.setPen(QColor("#b2c5cf")); y=pad
                    for label,crop in crops:
                        painter.drawText(pad,y+23,label); painter.drawImage(pad,y+label_h,crop)
                        y+=label_h+crop.height()+pad
                    painter.end()
                    assert board.save(str(args.screenshot.with_name("link-download-steam-layout-options.png")))
                    header=visual_find(root.contentItem(),"downloadHeaderButton")
                    snap=root.grabWindow(); ratio=snap.width()/root.width(); pos=header.mapToScene(QPointF(0,0))
                    badge_crop=snap.copy(round((pos.x()-4)*ratio),round((pos.y()-4)*ratio),round((header.width()+8)*ratio),round((header.height()+8)*ratio))
                    assert badge_crop.save(str(args.screenshot.with_name("link-download-badge.png")))
                root.setProperty("downloadsLayout",original_style)
                # Readability and end alignment at minimum window width.
                old_width=root.width();old_height=root.height()
                root.resize(950,old_height);QTest.qWait(300)
                for style in ("unified","table","artwork"):
                    root.setProperty("downloadsLayout",style);QTest.qWait(180)
                    controls=[visual_find(root.contentItem(),"queueRemove_"+str(i)) for i in range(3)]
                    xs=[c.mapToScene(QPointF(c.width(),0)).x() for c in controls]
                    right=page.mapToScene(QPointF(page.width(),0)).x()
                    assert max(xs)-min(xs)<1 and max(xs)<right, f"Queue overflows minimum width: {style}"
                    for i,c in enumerate(controls):
                        row=visual_find(root.contentItem(),"queueRow_"+str(i))
                        row_right=row.mapToScene(QPointF(row.width(),0)).x()
                        assert row_right-xs[i]>=9, "Remove control touches hover outline"
                root.resize(old_width,old_height);root.setProperty("downloadsLayout",original_style);QTest.qWait(300)
                for remaining in (2,1,0):
                    click(visual_find(root.contentItem(),"queueRemove_0"))
                    assert root.property("queuedCount")==remaining, "Queue remove control failed"
                assert not badge.isVisible(), "Badge shown when queue empty"
                # Dynamic Bridge starts empty; inject a synthetic matched row only
                # in self-test, never read the user's actual installed games.
                root.setProperty("page","steam");QTest.qWait(400)
                assert visual_find(root.contentItem(),"bridgePage").isVisible()
                assert visual_find(root.contentItem(),"bridgeDetailLibrary_0") is None
                fixture=next(dict(e) for e in backend.entries if e["id"]=="pm:fallout2.zip")
                fixture.update(catalogId=fixture["id"],originalTitle="Fallout 2 fixture",store="Steam",matchState="candidate",matchReason="Fixture only",installed=True,appId="38410")
                services._receive_bridge(dict(items=[fixture],installedCounts={"Steam":1,"GOG":0},compatibleCounts={"Steam":1,"GOG":0},ownedState="not_requested"))
                QTest.qWait(350)
                btn=visual_find(root.contentItem(),"bridgeDetailLibrary_0")
                assert btn is not None and btn.isVisible(), "Dynamic Bridge result missing"
                click(btn)
                assert root.property("page")=="port" and root.property("returnPage")=="steam"
                click(visual_find(root.contentItem(),"portBackButton"))
                assert root.property("page")=="steam"
                print("Link UI smoke test passed (catalog, navigation, details, queue, dynamic Bridge)")
                app.exit(0)
            except Exception as exc:
                print(f"UI smoke test failed: {exc}", file=sys.stderr)
                import traceback; traceback.print_exc()
                app.exit(1)
        QTimer.singleShot(500, verify)
    return app.exec()

if __name__ == "__main__":
    sys.exit(main())
