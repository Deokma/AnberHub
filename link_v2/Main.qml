import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtCore
import QtQuick.Dialogs

ApplicationWindow {
    id: win
    visible: true
    width: 1300
    height: 840
    minimumWidth: 950
    minimumHeight: 660
    title: "AnberHub Link"
    color: "#10141c"
    font.family: "Segoe UI"

    property string backdropStyle: "graphite"
    property string consoleIllustration: "slate"
    property string bannerTexture: "mixed-spaced"
    property string portDetailsLayout: "merged"
    property string downloadsLayout: "artwork"
    property string libraryLayout: "table"
    property string portraitLayout: "cinematic" // selected portrait presentation
    property string portraitDetailLayout: portraitLayout
    function portraitSource(sourceName) { return sourceName==="OldBits" || sourceName==="RomsFun" }
    function isInstalled(game) { return !!game.id && services.library.some(g=>g.catalogId===game.id) }
    function isQueued(game) { return !!game.id && !win.isInstalled(game) && (services.deviceTarget.queuedPackageIds || []).includes(game.id) }
    function romSourceStatus() {
        if(details.state==="busy")return "Проверяем сайт…"
        switch(details.data.sourceAvailability || "unknown"){
        case "available":return "Образ доступен на сайте"
        case "unavailable":return "Образ недоступен на сайте"
        default:return "Наличие образа не подтверждено"
        }
    }
    function sourceStatus(game,compact) {
        if(win.isInstalled(game)) return services.deviceState==="scanned" ? "На консоли" : "На консоли · снимок"
        const status=String(game.status || "").toLowerCase()
        if(game.source==="RomsFun") {
            const state=details.availabilityById[game.id] || "unknown"
            if(state==="unknown" && details.availabilityPendingIds.includes(game.id))return compact?"Проверяем…":"Проверяем наличие…"
            if(state==="unknown" && details.availabilityInspectedIds.includes(game.id))return compact?"Не подтверждено":"Наличие не подтверждено"
            return state==="available"?(compact?"Сайт: доступен":"Доступен на сайте"):state==="unavailable"?(compact?"Недоступен":"Недоступен на сайте"):(compact?"Не проверен":"Наличие не проверено")
        }
        if(status==="available") {
            if(game.source==="OldBits") return compact ? "Вышел" : "Вышел в OldBits Hub"
            if(!game.downloadable) return compact ? "В каталоге" : "Доступен у источника"
            return "Доступно"
        }
        if(status==="coming soon") return compact ? "Скоро" : "Скоро выйдет"
        if(status==="in development") return "В разработке"
        if(status==="early access") return "Ранний доступ"
        return game.status || "Неизвестно"
    }
    function statusColor(game) {
        if(win.isInstalled(game)) return win.accent
        if(game.source==="RomsFun") { const state=details.availabilityById[game.id] || "unknown";return state==="available"?win.accent:state==="unavailable"?"#d5b989":win.muted }
        const status=String(game.status || "").toLowerCase()
        return status==="available" && (game.downloadable || game.source==="OldBits") ? win.accent : status==="early access" ? "#d5b989" : win.muted
    }
    function hasSize(game) { return !!game.size && game.size!=="-" && game.size!=="—" }
    function externalProvider(game) { return game.source==="OldBits" || game.source==="RomsFun" }
    function validProviderPage(game) {
        const url=String(game.info || "")
        if(game.source==="OldBits") return /^https:\/\/oldbits\.net\/games\/[a-z0-9][a-z0-9_-]{0,100}$/.test(url)
        if(game.source==="RomsFun") return /^https:\/\/romsfun\.com\/roms\/[a-z0-9][a-z0-9_-]{0,100}\/[a-z0-9][a-z0-9_-]{0,100}\.html$/.test(url)
        return false
    }
    function requestProviderPage(game) {
        if(!validProviderPage(game)) { win.demoMessage("Страница источника недоступна."); return }
        providerWarning.game=Object.assign({},game)
        providerWarning.open()
    }
    function transferIcon() {
        if(selectedConsoleInstalled) return "icons/check-active.svg"
        if(selectedInstalling) return "icons/download-active.svg"
        switch(selectedJobState) {
        case "complete":return "icons/check-active.svg"
        case "downloading":return "icons/download-active.svg"
        case "error":return "icons/status-alert.svg"
        case "queued":return "icons/status-clock.svg"
        default:return selected.source==="OldBits" || selected.source==="RomsFun" || !selected.downloadable ? "icons/status-info.svg" : "icons/download.svg"
        }
    }
    Settings { category: "library"; property alias viewMode: win.libraryLayout }
    readonly property var backdropThemes: ({
        graphite: {left:"#12171e", right:"#12171e", hero1:"#1b232d", hero2:"#1b232d", hero3:"#202a36", illustration:"#293641", outline:"#3c4b57"},
        slate: {left:"#19222d", right:"#131b26", hero1:"#233240", hero2:"#202d3b", hero3:"#1c2938", illustration:"#304052", outline:"#4e6171"},
        mist: {left:"#1b1b20", right:"#16191e", hero1:"#22252c", hero2:"#20252d", hero3:"#1b242e", illustration:"#30383f", outline:"#464f58"}
    })
    readonly property var backdropPalette: backdropThemes[backdropStyle] || backdropThemes.graphite
    property color bg: "#10141c"
    property color panel: "#191f2a"
    property color border: "#2b3443"
    property color ink: "#eef4fc"
    property color muted: "#96a6b9"
    property color accent: "#76e5c4"
    property string page: "market"
    property string source: "Все"
    property string query: ""
    property bool readyOnly: false
    property var filterSelections: ({})
    property var pendingFilterSelections: null
    readonly property var catalogFilterKeys: filterSelections[source] || []
    function filterMenuGroups() {
        const entries=source==="RomsFun" ? services.romsfunObservedGames : source==="Отслеживаемые" ? watchlist.entries.concat(services.romsfunObservedGames) : services.romsfunObservedGames
        return backend.filterGroups(source,entries,details.availabilityById)
    }
    function queueCatalogFilters(keys) {
        const next=Object.assign({},pendingFilterSelections || filterSelections)
        next[source]=keys.slice()
        pendingFilterSelections=next
        if(!gridTween.running || gridTransitionPhase!=="out"){
            pendingGridMode=gridMode; pendingReadyOnly=false; pendingSource=source
            gridTween.restart()
        }
        // Request only the normal first catalog page if the combined view
        // selects RomsFun and no page has been visited yet.
        if(source==="Все" && keys.some(k=>k.includes("|RomsFun|")) && !services.romsfunHasCommittedPage && services.romsfunState!=="busy" && !catalogNetwork.offline)services.checkRomsfun()
    }
    readonly property int catalogPageSize: 40
    property int limit: catalogPageSize
    function catalogCountLabel(n) { const tens=n%100; const units=n%10; return n + (tens>=11 && tens<=14 ? " позиций" : units===1 ? " позиция" : units>=2 && units<=4 ? " позиции" : " позиций") }
    property int pendingGridMode: 4
    property bool pendingReadyOnly: false
    property string pendingSource: source
    property string gridTransitionPhase: "idle"
    function changeCatalogView(mode, ready, nextSource) {
        if(gridTween.running ? (pendingGridMode===mode && pendingReadyOnly===ready && pendingSource===nextSource) : (gridMode===mode && readyOnly===ready && source===nextSource)) return
        pendingGridMode=mode
        pendingReadyOnly=ready
        pendingSource=nextSource
        // Rapid input during fade-out changes the intended destination without
        // restarting the animation or exposing an intermediate catalog.
        if(gridTween.running && gridTransitionPhase==="out") return
        gridTween.restart()
    }
    SequentialAnimation {
        id: gridTween
        ScriptAction { script: win.gridTransitionPhase="out" }
        NumberAnimation { target: marketGrid; property: "opacity"; to: 0; duration: 100; easing.type: Easing.InOutCubic }
        ScriptAction { script: {
            // Repeater/model rebuilds are never rendered at partial opacity.
            marketGrid.opacity=0
            win.gridTransitionPhase="swap"
            if(win.readyOnly!==win.pendingReadyOnly || win.source!==win.pendingSource) win.limit=win.catalogPageSize
            win.gridMode=win.pendingGridMode
            win.readyOnly=win.pendingReadyOnly
            if(win.pendingFilterSelections!==null){win.filterSelections=win.pendingFilterSelections;win.pendingFilterSelections=null;win.limit=win.catalogPageSize}
            win.source=win.pendingSource
            if(win.source==="RomsFun" && !win.catalogNetwork.offline && (services.romsfunState==="idle" || services.romsfunState==="unavailable" || services.romsfunState==="blocked")) services.checkRomsfun()
        } }
        // Give the new delegates and image requests a few frames to settle.
        PauseAnimation { duration: 65 }
        ScriptAction { script: win.gridTransitionPhase="in" }
        NumberAnimation { target: marketGrid; property: "opacity"; to: 1; duration: 205; easing.type: Easing.OutCubic }
        onFinished: win.gridTransitionPhase="idle"
    }
    property int gridMode: 4
    Settings { category: "marketplace"; property alias cardLayout: win.gridMode }
    readonly property int queuedCount: {
        const revision=queueRevision
        let n=0
        for(let i=0;i<queue.count;i++) if(queue.get(i).gameState==="queued" || queue.get(i).gameState==="downloading") n++
        return n
    }
    readonly property int devicePendingCount:packages.deviceJobs.filter(x=>x.state==="queued" || x.state==="running").length
    readonly property int displayedQueueCount: Math.max(0,queuedCount-(queueFlight.inTransit?1:0))+devicePendingCount
    property int queueRevision: 0
    readonly property int activeTransferCount: {
        const revision=queueRevision
        let result=0
        for(let i=0;i<queue.count;i++) if(queue.get(i).gameState==="downloading") result++
        return result
    }
    readonly property int selectedJobIndex: { const count=queue.count; return queueIndex(selected.id) }
    readonly property bool selectedCached: !!selected.id && packages.cachedIds.includes(selected.id)
    readonly property bool selectedInstalling: packages.installing && installConfirm.ids.includes(selected.id)
    readonly property bool selectedConsoleInstalled: !!selected.id && services.library.some(g=>g.catalogId===selected.id)
    readonly property var selectedInstalledRecord: services.library.find(g=>g.catalogId===selected.id) || ({})
    readonly property string selectedJobState: { const revision=queueRevision; return selectedCached ? "complete" : selectedJobIndex>=0 ? queue.get(selectedJobIndex).gameState : "" }
    readonly property int selectedJobProgress: { const revision=queueRevision; return selectedCached ? 100 : selectedJobIndex>=0 ? queue.get(selectedJobIndex).gameProgress : 0 }
    readonly property var catalogNetwork: services.connectivity
    property bool romsfunReconnectPending: false
    function scheduleRomsfunAvailability() {
        if(page==="market" && source==="RomsFun" && services.romsfunState==="complete" &&
              services.romsfunHasCommittedPage && services.romsfunGames.length && !catalogNetwork.offline && !services.preview) {
            rfAvailabilityTimer.restart()
        } else {
            rfAvailabilityTimer.stop()
            details.leaveAvailabilityPage()
        }
    }
    Timer {
        id:rfAvailabilityTimer; interval:400; repeat:false
        onTriggered:if(win.page==="market" && win.source==="RomsFun" && services.romsfunState==="complete" && !win.catalogNetwork.offline && !services.preview)details.ensureAvailabilityPage(services.romsfunGames.slice(0,12))
    }
    onSourceChanged:scheduleRomsfunAvailability()
    Component.onCompleted: {
        if(catalogNetwork)catalogNetwork.setActive(page==="market")
        scheduleRomsfunAvailability()
    }
    Connections {
        target: win.catalogNetwork
        function onChanged() { if(win.catalogNetwork.offline)win.scheduleRomsfunAvailability() }
        function onReloaded() {
            if(win.page==="market" && win.source==="RomsFun") {
                if(services.romsfunState==="busy")
                    win.romsfunReconnectPending=true
                else
                    services.checkRomsfun()
            }
        }
    }
    Connections {
        target: services
        function onRomsfunChanged() {
            win.scheduleRomsfunAvailability()
            if(win.romsfunReconnectPending && services.romsfunState!=="busy") {
                win.romsfunReconnectPending=false
                if(services.romsfunState!=="complete" && win.source==="RomsFun" &&
                   win.page==="market" && !win.catalogNetwork.offline)
                    Qt.callLater(function() { services.checkRomsfun() })
            }
        }
    }
    property var result: source==="RomsFun" ? romsfunResult() : source==="Отслеживаемые" ? watchlistResult() : (readyOnly && !catalogFilterKeys.length ? backend.catalog(source,query,true,limit) : backend.filteredCatalog(source,query,catalogFilterKeys,details.availabilityById,limit,source==="Все" ? services.romsfunObservedGames : []))
    function watchlistResult() {
        let q=query.trim().toLowerCase()
        let rows=backend.filterEntries(watchlist.entries.filter(g=>(!q || g.title.toLowerCase().includes(q)) && (!readyOnly || g.ready)),catalogFilterKeys,details.availabilityById)
        return {items:rows.slice(0,limit),total:rows.length}
    }
    function romsfunCountLabel() {
        if(!services.romsfunHasCommittedPage) return services.romsfunState==="busy" ? "Загрузка…" : "Нет данных"
        let first=services.romsfunStart, last=services.romsfunEnd, total=services.romsfunTotal
        let range=first>=0 && last>=0 ? (first===last ? String(first) : first+"–"+last) : String(services.romsfunGames.length)+" на странице"
        if(total>=0) range += " из "+ total
        if(query.trim() || catalogFilterKeys.length) range=win.result.total+" найдено · "+range
        return range
    }
    function romsfunResult() {
        let q=query.trim().toLowerCase()
        let rows=backend.filterEntries(services.romsfunGames.filter(g=>!q || g.title.toLowerCase().includes(q)),catalogFilterKeys,details.availabilityById)
        return {items:rows.slice(0,limit),total:rows.length}
    }
    property var selected: ({})
    property var localSelected: ({})
    property string returnPage: "market"
    property real returnScroll: 0
    readonly property string activePage: (page==="port" || page==="local") ? returnPage : page
    property bool sidebarHidden: false
    readonly property bool canHideSidebar: page==="market" || page==="library" || page==="port" || page==="local"
    property real sidebarWidth: canHideSidebar && sidebarHidden ? 0 : 218
    Behavior on sidebarWidth { NumberAnimation { duration: 270; easing.type: Easing.InOutCubic } }
    Settings { category: "interface"; property alias menuHidden: win.sidebarHidden }
    Shortcut { sequence: "Ctrl+B"; enabled: win.canHideSidebar; onActivated: win.sidebarHidden=!win.sidebarHidden }
    onPageChanged: {
        if(catalogNetwork) catalogNetwork.setActive(page==="market")
        scheduleRomsfunAvailability()
        Qt.callLater(function() { if(scroll && scroll.contentItem) scroll.contentItem.contentY=0 })
        pageTween.restart()
    }
    ParallelAnimation {
        id: pageTween
        NumberAnimation { target: content; property: "opacity"; from: 0.16; to: 1; duration: 280; easing.type: Easing.OutCubic }
        NumberAnimation { target: contentShift; property: "x"; from: 10; to: 0; duration: 280; easing.type: Easing.OutCubic }
    }

    property var pages: [
        {key:"device", icon:"gamepad-2", label:"Устройства"},
        {key:"library", icon:"library-big", label:"Моя библиотека"},
        {key:"market", icon:"store", label:"Маркетплейс"},
        {key:"downloads", icon:"download", label:"Загрузки"},
        {key:"steam", icon:"link", label:"Steam Bridge"},
        {key:"settings", icon:"settings", label:"Настройки"}
    ]
    property var titles: ({"port":"Порт","device":"Устройства", "library":"Моя библиотека", "market":"Маркетплейс", "downloads":"Загрузки","steam":"Steam Bridge","settings":"Настройки"})
    property var descriptions: ({"port":"","device":"Подключение и обслуживание вашей консоли", "library":"Игры и пакеты на консоли и ПК", "market":"Откройте новые игры для своей консоли", "downloads":"От загрузки до установки — в одном месте","steam":"Перенос оригинальных файлов из игр, которыми вы владеете","settings":"Настройте приложение под себя"})

    ListModel { id: queue }
    function demoMessage(message,detail) { notice.text = message; notice.detail=detail || ""; notice.open() }
    property var selectedBridgeRow: ({})
    function openGame(game, bridgeRow) {
        selectedBridgeRow=bridgeRow || ({})
        returnPage = page
        returnScroll = scroll.contentItem.contentY
        selected = game
        page = "port"
    }
    function openLibraryGame(game) {
        if(game.pcCached || services.preview) { openGame(game); return }
        if(game.catalogId) {
            const entry=Object.assign({},backend.entryById(game.catalogId))
            if(entry.id) { if(game.art)entry.art=game.art; openGame(entry); return }
        }
        returnPage=page
        returnScroll=scroll.contentItem.contentY
        localSelected=Object.assign({},game)
        page="local"
    }
    function libraryStatus(game) {
        if(game.pcCached) return win.isInstalled(game) ? "На ПК и на консоли" : win.isQueued(game) ? "В очереди PortMaster" : "Скачано на ПК"
        if(services.preview) return game.updateAvailable?"Доступно обновление":"Установлено"
        if(game.updateState==="current")return "Версия актуальна"
        if(game.updateState==="update_available")return "Есть обновление"
        if(game.recordType==="port" && game.updateState)return "Версия не подтверждена"
        return game.recordType==="rom" || game.romFile || game.kind==="ROM" || game.isRom ? "ROM найден" : "Лаунчер найден"
    }
    function backFromPort() {
        page = returnPage
        Qt.callLater(function() { scroll.contentItem.contentY=returnScroll })
    }
    Shortcut { sequence: "Alt+Left"; enabled:win.page==="port" || win.page==="local"; onActivated:win.backFromPort() }
    function queueIndex(gameId) {
        if(!gameId) return -1
        for(let i=0;i<queue.count;i++) if(queue.get(i).gameId===gameId) return i
        return -1
    }
    function queueGame(game, sourceItem) {
        if(!game.id || queueIndex(game.id)>=0 || packages.cachedIds.includes(game.id)) return
        if(!packages.enqueue(game.id)) { win.demoMessage("Пакет недоступен или предыдущая загрузка ещё отменяется."); return }
        if(sourceItem) queueFlight.begin(sourceItem, game.id)
        queue.append({"gameId":game.id, "gameTitle":game.title, "gameSource":game.source, "gameSize":game.size, "gameArt":game.art || "", "gameState":"queued", "gameProgress":0})
        queueRevision++
    }
    function cancelJob(gameId) {
        const index=queueIndex(gameId)
        if(index<0) return
        packages.cancel(gameId)
        if(queueFlight.gameId===gameId) queueFlight.abort()
        queue.remove(index)
        queueRevision++
    }
    // Updates from the background package worker, or synthetic states during self-test.
    function setJobProgress(gameId,state,percent) {
        const index=queueIndex(gameId)
        if(index<0 || (state!=="queued" && state!=="downloading" && state!=="complete" && state!=="error")) return
        queue.setProperty(index,"gameState",state)
        queue.setProperty(index,"gameProgress",state==="queued"?0:Math.max(0,Math.min(100,Math.round(Number(percent)||0))))
        queueRevision++
    }

    Connections {
        target: packages
        function onProgress(id, state, percent) { win.setJobProgress(id,state,percent) }
        function onFailed(id,message) {
            win.setJobProgress(id,"error",0)
            win.demoMessage("Загрузка не завершена: "+message)
        }
    }

    function canRemoveGame(game) {
        return win.usbStageSupported && !!game.id && ["rom","port"].includes(game.recordType) &&
               services.library.some(g=>g.id===game.id) && !packages.cacheBusy && !packages.installing &&
               !romWorkflow.busy && packages.gameRemoval.state!=="checking" && packages.batchRemoval.state!=="checking"
    }
    function requestConsoleDelete(game) {
        if(!canRemoveGame(game)) return
        gameRemoveDialog.record=Object.assign({},game)
        gameRemoveDialog.serial=services.deviceTarget.serial
        packages.checkGameRemoval(gameRemoveDialog.serial,gameRemoveDialog.record)
        gameRemoveDialog.open()
    }
    function consoleSelectedRecords(ids) { return services.library.filter(g=>ids.includes(g.id)) }
    function canBatchRemove(ids) {
        const rows=consoleSelectedRecords(ids)
        return ids.length>0 && ids.length<=128 && rows.length===ids.length && rows.every(g=>win.canRemoveGame(g))
    }
    function requestBatchConsoleDelete(ids) {
        if(!canBatchRemove(ids))return
        batchDeleteDialog.serial=services.deviceTarget.serial
        packages.checkBatchRemoval(batchDeleteDialog.serial,consoleSelectedRecords(ids))
        batchDeleteDialog.open()
    }
    function canCheckUpdates(ids) {
        return win.usbStageSupported && !packages.installing && !romWorkflow.busy && !packages.cacheBusy && packages.batchRemoval.state!=="checking" &&
               consoleSelectedRecords(ids).some(g=>g.recordType==="port")
    }
    function checkConsoleUpdates(ids) {
        const records=consoleSelectedRecords(ids).filter(g=>g.recordType==="port").slice(0,128)
        if(canCheckUpdates(ids))packages.checkUpdatesUSB(services.deviceTarget.serial,records)
    }
    function consoleUpdatesEligible(ids) {
        if(packages.updateSerial!==services.deviceTarget.serial)return []
        return consoleSelectedRecords(ids).filter(g=>packages.updateChecks[g.id]?.updateAvailable && packages.updateChecks[g.id]?.updateInstallEligible)
    }
    function canApplyUpdates(ids) {
        return win.usbStageSupported && !packages.installing && !romWorkflow.busy && !packages.cacheBusy && packages.batchRemoval.state!=="checking" && consoleUpdatesEligible(ids).length>0
    }
    function requestConsoleUpdates(ids) {
        if(!canApplyUpdates(ids))return
        updateConfirm.records=consoleUpdatesEligible(ids)
        updateConfirm.serial=services.deviceTarget.serial
        updateConfirm.open()
    }
    function deviceJobState(state) {
        const names={queued:"В очереди",running:"Выполняется",verified:"Проверено",complete:"Готово",staged:"ZIP передан",blocked:"Недоступно",error:"Ошибка",cancelled:"Отменено"}
        return names[state] || state
    }
    function requestDelete(ids) {
        const verified=ids.filter(id=>packages.cachedIds.includes(id))
        if(!verified.length || packages.cacheBusy || packages.installing) return
        deletePackageDialog.ids=verified
        deletePackageDialog.open()
    }
    readonly property bool usbStageSupported:services.deviceState==="scanned" && services.deviceTarget.kind==="adb" && services.deviceTarget.usbStageSupported
    function installableIds(ids) { return ids.filter(id=>!services.library.some(g=>g.catalogId===id)) }
    function canInstallIds(ids) {
        ids=installableIds(ids)
        const cached=packages.cachedIds
        if(services.deviceState!=="scanned" || !(win.usbStageSupported || (!services.deviceTarget.readOnly && ["sd","wifi"].includes(services.deviceTarget.kind))) || romWorkflow.busy || packages.installing || packages.cacheBusy || !ids.length || !ids.every(id=>cached.includes(id))) return false
        const rows=backend.cachedLibrary(ids)
        return rows.length===ids.length && rows.every(g=>g.canStage)
    }
    function requestInstall(ids) {
        if(!canInstallIds(ids)) return
        installConfirm.ids=installableIds(ids)
        installConfirm.target=Object.assign({},services.deviceTarget)
        installConfirm.destination=services.deviceLabel
        installConfirm.directAllowed=installConfirm.target.kind==="adb" && backend.cachedLibrary(installConfirm.ids).every(g=>g.ready)
        installConfirm.method=installConfirm.directAllowed?"direct":"stage"
        installConfirm.open()
    }
    Connections {
        target: packages
        function onRemoved(gameId) {
            const index=win.queueIndex(gameId)
            if(index>=0) { queue.remove(index); win.queueRevision++ }
            libraryPage.pcSelectedIds=libraryPage.pcSelectedIds.filter(id=>id!==gameId)
        }
        function onCacheChanged() { libraryPage.pcSelectedIds=libraryPage.pcSelectedIds.filter(id=>packages.cachedIds.includes(id)) }
        function onUpdatesFinished(result) {
            let message="Актуальных портов: "+result.current+". Новых версий: "+result.available+"."
            if(result.unknown)message+=" Не удалось подтвердить: "+result.unknown+"."
            if(result.available)message+=" Обновление доступно для проверенных самостоятельных портов с исходным ZIP."
            win.demoMessage(message)
        }
        function onUpdatesApplied(result) { if(result.completed>0 && services.deviceTarget.kind==="adb")services.refreshDevice();win.demoMessage("Обновлено: "+result.completed+". Ошибок: "+result.errors+". Отменено: "+result.cancelled+". Старые версии сохранены в резервных папках.") }
        function onBatchFinished(result) {
            if(result.completed>0 && services.deviceTarget.kind==="adb")services.refreshDevice()
            let message="Удалено игр: "+result.completed+". Файлы перемещены в резервные папки."
            if(result.blocked || result.errors || result.cancelled)message+="\nНедоступно: "+result.blocked+" · ошибки: "+result.errors+" · отменено: "+result.cancelled+"."
            win.demoMessage(message)
        }
        function onOperationFailed(message) { win.demoMessage(message) }
        function onGameRemoved(recordId,title,backup) { if(win.page==="local" && win.localSelected.id===recordId)win.backFromPort(); services.refreshDevice(); win.demoMessage("Игра «"+title+"» удалена из библиотеки.\nПри необходимости обновите список игр на консоли.",backup) }
        function onHubRemoved(version,backup) { win.demoMessage("AnberHub "+version+" удалён из списка игр. Файлы сохранены в резервной папке на консоли.",backup); if(services.deviceTarget.kind==="adb")services.scanUSB() }
        function onHubInstallFinished(version,destination) { win.demoMessage("AnberHub "+version+" установлен. Запусти его в разделе Ports на консоли."); if(services.deviceTarget.kind==="adb")services.scanUSB() }
        function onInstallFinished(rows) {
            const installed=rows.filter(row=>row.status==="installed").length
            const staged=rows.length-installed
            if((installed>0 || staged>0) && services.deviceTarget.kind==="adb")services.refreshDevice()
            let message=installed>0?"Установлено на консоль: "+installed+". Файлы проверены.":""
            if(staged>0)message+=(message?"\n":"")+"Передано ZIP-пакетов: "+staged+". Это ещё не установка. Для обработки архивов нужен PortMaster."
            win.demoMessage(message)
        }
        function onFingerprintRequested(addr,fp) {
            fingerprintDialog.romRequest=false
            fingerprintDialog.installRequest=true
            fingerprintDialog.deviceAddress=addr
            fingerprintDialog.fingerprint=fp
            fingerprintDialog.open()
        }
    }

    component ArtworkFrame: Item {
        id: frameArt
        property string artwork: ""
        property string gameTitle: ""
        property bool portraitHint: false
        property bool detailFit: false
        property bool showFallback: true
        property bool portrait: portraitHint || (foregroundArt.status===Image.Ready && foregroundArt.implicitHeight>foregroundArt.implicitWidth*1.14)
        property string layoutMode: win.portraitLayout
        property bool leavesLetterbox: foregroundArt.status===Image.Ready && (foregroundArt.paintedWidth < width-4 || foregroundArt.paintedHeight < height-4)
        property bool cinematic: layoutMode==="cinematic" && leavesLetterbox
        property bool loaded: foregroundArt.status===Image.Ready
        readonly property bool failed: foregroundArt.status===Image.Error
        clip: true
        Rectangle { anchors.fill: parent; color: "#14212a"; visible: frameArt.layoutMode!=="legacy" }
        Image {
            anchors.fill: parent; source: frameArt.cinematic ? frameArt.artwork : ""
            sourceSize.width: 38; sourceSize.height: 38
            asynchronous: true; smooth: true; fillMode: Image.PreserveAspectCrop
            opacity: status===Image.Ready ? 0.43 : 0
            Behavior on opacity { NumberAnimation { duration:170; easing.type:Easing.OutCubic } }
            visible: frameArt.cinematic
        }
        Rectangle { anchors.fill: parent; color: "#111b24"; opacity: 0.22; visible: frameArt.cinematic }
        Text {
            anchors.centerIn: parent; text: frameArt.gameTitle.slice(0,2).toUpperCase()
            font.pixelSize: Math.min(42,parent.height*0.36); font.weight: Font.Bold
            color: "#b1d0d5"; opacity: frameArt.showFallback && !frameArt.loaded ? 0.72 : 0; visible: opacity>0
            Behavior on opacity { NumberAnimation { duration:130; easing.type:Easing.OutCubic } }
        }
        Image {
            id: foregroundArt
            objectName: "artworkForeground"
            anchors.fill: parent
            anchors.margins: 0
            source: frameArt.artwork
            sourceSize.width: frameArt.detailFit ? 1024 : 640
            sourceSize.height: frameArt.detailFit ? 1024 : 640
            asynchronous: true; smooth: true
            fillMode: Image.PreserveAspectFit
            opacity: status===Image.Ready ? 1 : 0
            visible: opacity>0
            Behavior on opacity { NumberAnimation { duration:170; easing.type:Easing.OutCubic } }
        }
    }

    component LabelText: Text {
        color: win.ink
        font.pixelSize: 14
        elide: Text.ElideRight
    }
    component Caption: Text {
        color: win.muted
        font.pixelSize: 12
        elide: Text.ElideRight
    }
    component FollowButton: Button {
        id: followButton
        required property var game
        property int buttonSize: 28
        property bool following: !!game && watchlist.ids.includes(game.id)
        text: ""
        Accessible.name: following ? "Не отслеживать" : "Отслеживать"
        hoverEnabled: true
        implicitWidth:buttonSize; implicitHeight:buttonSize
        leftPadding:5; rightPadding:5; topPadding:5; bottomPadding:5
        background: Rectangle {
            radius: followButton.buttonSize*0.28
            color: followButton.following ? "#d9432c39" : followButton.hovered ? "#e633414c" : "#c91b232e"
            border.color: followButton.following ? "#df8298" : "#51616c"
            border.width: followButton.hovered || followButton.following ? 1 : 0
            Behavior on color { ColorAnimation { duration:140 } }
            Behavior on border.color { ColorAnimation { duration:140 } }
        }
        contentItem: Image {
            id:heartIcon
            source: followButton.following ? "icons/heart-active.svg" : "icons/heart.svg"
            fillMode: Image.PreserveAspectFit; sourceSize.width: 96; sourceSize.height:96; smooth:true
            transform: Scale { id: heartScale; origin.x: heartIcon.width/2; origin.y: heartIcon.height/2; xScale:1; yScale:xScale }
        }
        SequentialAnimation {
            id: heartPulse
            NumberAnimation { target:heartScale; property:"xScale"; to:1.28; duration:100; easing.type:Easing.OutCubic }
            NumberAnimation { target:heartScale; property:"xScale"; to:1; duration:160; easing.type:Easing.OutBack }
        }
        onClicked: { watchlist.toggle(game); heartPulse.restart() }
        SmoothTip { visible: followButton.hovered; text: followButton.following ? "Не отслеживать" : "Отслеживать" }
    }
    Connections {
        target: services
        function onDeviceChanged() { if(services.deviceState!=="scanned")packages.clearUpdateChecks() }
        function onLibraryChanged() {
            libraryPage.consoleSelectedIds=libraryPage.consoleSelectedIds.filter(id=>services.library.some(g=>g.id===id))
        }
    }
    component DeviceJobsPanel: Panel {
        id:deviceJobsPanel
        visible:packages.deviceJobs.length>0
        color:"#182631"
        height:deviceJobsBody.implicitHeight+24
        Column {
            id:deviceJobsBody; x:12; y:12; width:parent.width-24; spacing:9
            RowLayout {
                width:parent.width; spacing:8
                ColumnLayout {
                    Layout.fillWidth:true; spacing:3
                    LabelText { text:"Операции на консоли"; font.pixelSize:17; font.weight:Font.Bold; Layout.fillWidth:true }
                    Caption {
                        text:packages.deviceJobs.filter(x=>x.state==="queued").length+" в очереди · "+packages.deviceJobs.filter(x=>x.state==="running").length+" выполняется · "+packages.deviceJobs.filter(x=>x.state==="complete" || x.state==="staged" || x.state==="verified").length+" обработано"
                        Layout.fillWidth:true
                    }
                }
                LinkButton { visible:packages.installing; text:"Остановить очередь"; onClicked:packages.cancelInstall() }
            }
            ListView {
                objectName:"deviceJobList"; width:parent.width; height:Math.min(240,packages.deviceJobs.length*47)
                clip:true; model:packages.deviceJobs; spacing:3; boundsBehavior:Flickable.StopAtBounds
                ScrollBar.vertical:ScrollBar {}
                delegate:Rectangle {
                    required property var modelData
                    width:ListView.view.width-6; height:44; radius:6; color:"#202d39"
                    Item {
                        anchors.fill:parent; anchors.margins:7
                        ColumnLayout {
                            anchors.left:parent.left; anchors.right:jobProgressSlot.left; anchors.rightMargin:12
                            anchors.verticalCenter:parent.verticalCenter; spacing:2
                            LabelText { text:modelData.title; Layout.fillWidth:true; font.pixelSize:12 }
                            Caption { visible:!!modelData.message || !!modelData.backup; text:modelData.backup || modelData.message; Layout.fillWidth:true; font.pixelSize:10 }
                        }
                        Item {
                            id:jobProgressSlot
                            objectName:"deviceJobProgress_"+modelData.id
                            anchors.horizontalCenter:parent.horizontalCenter; anchors.verticalCenter:parent.verticalCenter
                            width:Math.min(240,Math.max(112,parent.width*.26)); height:5
                            TransferTrack { anchors.fill:parent; visible:modelData.state==="running" && modelData.percent>0; percent:modelData.percent }
                            ScanTrack { anchors.fill:parent; visible:modelData.state==="running" && modelData.percent===0; active:visible }
                        }
                        RowLayout {
                            anchors.right:parent.right; anchors.verticalCenter:parent.verticalCenter; spacing:10
                            Caption { objectName:"deviceJobType_"+modelData.id; text:modelData.operation==="remove"?"Удаление":modelData.operation==="install"?"Установка":modelData.operation==="update_check"?"Проверка":modelData.operation==="update"?"Обновление":"Передача ZIP"; Layout.preferredWidth:100; Layout.minimumWidth:100; Layout.maximumWidth:100; elide:Text.ElideRight }
                            Caption { objectName:"deviceJobState_"+modelData.id; text:win.deviceJobState(modelData.state); color:modelData.state==="error"?"#ef9a9a":modelData.state==="blocked" || modelData.state==="cancelled"?"#d5b989":modelData.state==="queued"?win.muted:win.accent; Layout.preferredWidth:100; Layout.minimumWidth:100; Layout.maximumWidth:100 }
                        }
                    }
                    SmoothTip { visible:jobHover.hovered && (!!modelData.backup || !!modelData.message); text:modelData.backup || modelData.message }
                    HoverHandler { id:jobHover }
                }
            }
        }
    }
    component PCSelection: CheckBox {
        id: pcCheck
        required property string gameId
        objectName:"libraryCheck_"+gameId
        checked: libraryPage.selectedIds.includes(gameId)
        visible: true
        enabled:!packages.installing && packages.batchRemoval.state!=="checking"
        implicitWidth: 22; implicitHeight: 24
        padding: 1
        indicator: Rectangle {
            width: 18; height:18; x:2; y:(pcCheck.height-height)/2; radius:4
            border.color: pcCheck.checked ? win.accent : "#57707d"
            color: pcCheck.checked ? "#294842" : "#182631"
            Image { anchors.centerIn: parent; width:15; height:15; source:"icons/check-active.svg"; visible:pcCheck.checked; sourceSize.width:60; sourceSize.height:60 }
        }
        onClicked: libraryPage.toggleSelection(gameId)
    }
    component LibraryActions: RowLayout {
        id: libActions
        required property var game
        property string suffix: ""
        spacing: 7
        Layout.preferredWidth:144; Layout.minimumWidth:144; Layout.maximumWidth:144
        Item { Layout.fillWidth:true }
        LinkButton {
            objectName: "libraryUpdate_"+libActions.suffix
            visible:libActions.game.recordType!=="rom"; text:libActions.game.pcCached?(win.isInstalled(libActions.game)?"Установлено":"Установить"):(libActions.game.updateState==="current"?"Актуально":libActions.game.updateAvailable?"Обновить":"Проверить"); enabled: libActions.game.pcCached ? win.canInstallIds([libActions.game.id]) : services.preview ? libActions.game.updateAvailable : libActions.game.updateAvailable ? win.canApplyUpdates([libActions.game.id]) : libActions.game.updateState!=="current" && win.canCheckUpdates([libActions.game.id]); primary: enabled
            Layout.preferredWidth:96; Layout.minimumWidth:96; Layout.maximumWidth:96
            Layout.preferredHeight:32; Layout.minimumHeight:32; Layout.maximumHeight:32
            implicitHeight: 32; font.pixelSize: 12; leftPadding: 7; rightPadding: 7
            onClicked: libActions.game.pcCached ? win.requestInstall([libActions.game.id]) : services.preview ? libraryPage.mockAction(libActions.game,"Обновить") : libActions.game.updateAvailable ? win.requestConsoleUpdates([libActions.game.id]) : win.checkConsoleUpdates([libActions.game.id])
        }
        LinkButton {
            id: libRemove
            enabled: libActions.game.pcCached ? !packages.cacheBusy && !packages.installing : services.preview || win.canRemoveGame(libActions.game)
            objectName: "libraryRemove_"+libActions.suffix
            text: ""; Accessible.name: "Удалить игру (демо)"; hoverEnabled: true
            Layout.preferredWidth:34; Layout.minimumWidth:34; Layout.maximumWidth:34
            Layout.preferredHeight:32; Layout.minimumHeight:32; Layout.maximumHeight:32
            topPadding: 8; bottomPadding: 8; leftPadding: 8; rightPadding: 8
            contentItem: Image { source: "icons/trash.svg"; fillMode: Image.PreserveAspectFit; sourceSize.width: 64; sourceSize.height: 64 }
            onClicked: libActions.game.pcCached ? win.requestDelete([libActions.game.id]) : services.preview ? libraryPage.mockAction(libActions.game,"Удалить") : win.requestConsoleDelete(libActions.game)
            SmoothTip { visible: libRemove.hovered; text: "Удалить игру" }
        }
    }
    component LibraryRow: Rectangle {
        id: libRow
        required property var game
        required property string suffix
        property bool separate: false
        height: separate?76:65
        radius: separate?13:8
        color: separate?"#19222e":"#182631"
        border.width: separate?1:0; border.color: win.border
        HoverHandler { id: libHover; acceptedDevices: PointerDevice.Mouse; blocking: false }
        Rectangle { anchors.fill: parent; radius: parent.radius; color: "#20323c"; opacity: libHover.hovered?1:0; Behavior on opacity { NumberAnimation { duration: 180 } } }
        RowLayout {
            anchors.fill: parent; anchors.margins: 10; spacing: 12
            PCSelection { gameId: libRow.game.id; Layout.preferredWidth:22 }
            Rectangle {
                Layout.preferredWidth: 92; Layout.preferredHeight: 48; radius: 7; color: libRow.game.color; clip: true
                ArtworkFrame { anchors.fill: parent; artwork: libRow.game.art; gameTitle: libRow.game.title; portraitHint: win.portraitSource(libRow.game.source) }
                MouseArea { anchors.fill:parent; cursorShape:Qt.PointingHandCursor; onClicked:win.openLibraryGame(libRow.game) }
            }
            ColumnLayout {
                Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
                LabelText { text: libRow.game.title; font.weight: Font.DemiBold; Layout.fillWidth: true; MouseArea { objectName:"libraryOpen_"+libRow.suffix; anchors.fill:parent; cursorShape:Qt.PointingHandCursor; onClicked:win.openLibraryGame(libRow.game) } }
                Caption { text:libRow.game.recordType==="rom" ? libRow.game.platform : libRow.game.source; Layout.fillWidth:true }
            }
            LabelText { text: libRow.game.demoSize; font.pixelSize: 13; Layout.preferredWidth: 75; Layout.minimumWidth: 75; Layout.maximumWidth: 75 }
            Item {
                Layout.preferredWidth: 142; Layout.minimumWidth: 142; Layout.maximumWidth: 142; Layout.preferredHeight: 22
                Row { spacing: 6; anchors.verticalCenter: parent.verticalCenter
                    Rectangle { width: 7; height: 7; radius: 4; color: libRow.game.updateAvailable || win.isQueued(libRow.game)?"#d7ae73":win.accent; anchors.verticalCenter: parent.verticalCenter }
                    Caption { text:win.libraryStatus(libRow.game); color: libRow.game.updateAvailable || win.isQueued(libRow.game)?"#d5b989":win.accent; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter }
                }
            }
            LibraryActions { game: libRow.game; suffix: libRow.suffix }
        }
        Rectangle { visible: !libRow.separate; x: 10; width: parent.width-20; height: 1; color: "#2c3d48"; anchors.bottom: parent.bottom }
    }

    component TransferTrack: Rectangle {
        property real percent: 0
        height: 5; radius: 3; color: "#34434e"
        Rectangle {
            height: parent.height; width: parent.width*Math.max(0,Math.min(100,parent.percent))/100
            radius: parent.radius; color: win.accent
            Behavior on width { NumberAnimation { duration: 200; easing.type: Easing.OutCubic } }
        }
    }
    component ScanTrack: Rectangle {
        id:scanTrack
        property int completed:0
        property int total:0
        property bool active:false
        implicitHeight:5; height:5; radius:3; color:"#34434e"; clip:true
        Rectangle {
            id:scanFill
            height:parent.height; radius:parent.radius; color:win.accent
            width:scanTrack.total>0 ? parent.width*Math.min(1,Math.max(0,scanTrack.completed/scanTrack.total)) : parent.width*.27
            x:scanTrack.total>0 ? 0 : -width
            Behavior on width { NumberAnimation { duration:160; easing.type:Easing.OutCubic } }
        }
        SequentialAnimation {
            running:scanTrack.active && scanTrack.visible && scanTrack.total<=0
            loops:Animation.Infinite
            NumberAnimation { target:scanFill; property:"x"; from:-scanFill.width; to:scanTrack.width; duration:1050; easing.type:Easing.InOutSine }
        }
        onTotalChanged:if(total>0)scanFill.x=0
    }
    component Panel: Rectangle {
        color: win.panel
        radius: 15
        border.color: win.border
        border.width: 1
    }
    component LinkButton: Button {
        id: b
        property bool primary: false
        property bool selected: false
        scale: down && !selected ? 0.97 : 1
        Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
        implicitHeight: 38
        leftPadding: 14
        rightPadding: 14
        font.pixelSize: 13
        font.weight: Font.DemiBold
        background: Rectangle {
            radius: 9
            color: !b.enabled ? "#232a34" : b.primary ? (b.hovered ? "#9af3d9" : win.accent) : b.selected ? "#294842" : b.hovered ? "#303b4b" : "#232b38"
            border.color: b.selected ? "#548d80" : "transparent"
            Behavior on border.color { ColorAnimation { duration: 160 } }
            Behavior on color { ColorAnimation { duration: 130 } }
        }
        contentItem: Text {
            text: b.text
            color: b.primary && b.enabled ? "#112821" : !b.enabled ? "#8290a1" : b.selected ? win.accent : win.ink
            font: b.font
            Behavior on color { ColorAnimation { duration: 160 } }
            horizontalAlignment: Text.AlignHCenter
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
    }

    component LinkField: TextField {
        id: field
        implicitHeight:42; padding:12; color:win.ink
        placeholderTextColor:"#78889d"; selectionColor:"#38796b"
        font.pixelSize:13; selectByMouse:true
        verticalAlignment:TextInput.AlignVCenter
        background:Rectangle { radius:9; color:"#18222e"; border.color:field.activeFocus?win.accent:win.border; Behavior on border.color { ColorAnimation { duration:130 } } }
    }
    component LinkDialog: Dialog {
        parent:Overlay.overlay; anchors.centerIn:parent; modal:true
        padding:20; standardButtons:Dialog.NoButton
        header:Item { implicitHeight:0; visible:false }
        footer:Item { implicitHeight:0; visible:false }
        background:Panel { color:"#1b2733"; radius:15; border.color:"#3b4e5e" }
        enter:Transition { NumberAnimation { property:"opacity"; from:0; to:1; duration:160 } }
        exit:Transition { NumberAnimation { property:"opacity"; from:1; to:0; duration:120 } }
    }
    component SmoothTip: ToolTip {
        id: smoothTip
        enabled: false
        focus: false
        modal: false
        delay: 1100
        timeout: 5000
        padding: 9
        topPadding: 6
        bottomPadding: 9
        transformOrigin: Item.Top
        y: parent ? parent.height + 8 : 8
        background: Rectangle { radius: 7; color: "#28323f"; border.color: "#435665" }
        contentItem: Text { text: smoothTip.text; color: win.ink; font.pixelSize: 12 }
        enter: Transition {
            ParallelAnimation {
                NumberAnimation { property: "opacity"; from: 0.0; to: 1.0; duration: 180; easing.type: Easing.OutCubic }
                NumberAnimation { property: "scale"; from: 0.95; to: 1.0; duration: 180; easing.type: Easing.OutCubic }
            }
        }
        exit: Transition {
            ParallelAnimation {
                NumberAnimation { property: "opacity"; to: 0.0; duration: 130; easing.type: Easing.InCubic }
                NumberAnimation { property: "scale"; to: 0.97; duration: 130; easing.type: Easing.InCubic }
            }
        }
    }

    // One small scene-graph overlay; no Canvas repaint or input interception.
    Item {
        id: queueFlight
        objectName: "queueFlightOverlay"
        parent: win.contentItem
        anchors.fill: parent
        z: 100
        enabled: false
        property string gameId: ""
        property bool inTransit: false
        property bool landing: false
        property real progress: 0
        property real landingProgress: 1
        property point sourcePoint: Qt.point(0,0)
        readonly property real iconScale: landing ? 1+0.23*Math.sin(Math.PI*landingProgress) : 1
        function abort() {
            flightAnimation.stop()
            inTransit=false; landing=false; progress=0; landingProgress=1; gameId=""
        }
        function begin(sourceItem,id) {
            abort()
            sourcePoint=sourceItem.mapToItem(queueFlight,sourceItem.width/2,sourceItem.height/2)
            gameId=id; progress=0; landingProgress=0; inTransit=true
            flightAnimation.start()
        }
        function pointAt(t) {
            const to=downloadHeader.mapToItem(queueFlight,downloadHeader.width/2,downloadHeader.height/2)
            const f=1-t, dx=to.x-sourcePoint.x, dy=to.y-sourcePoint.y
            const cx=sourcePoint.x+dx*0.68+32
            const cy=sourcePoint.y+dy*0.18
            return Qt.point(f*f*sourcePoint.x+2*f*t*cx+t*t*to.x,f*f*sourcePoint.y+2*f*t*cy+t*t*to.y)
        }
        Repeater {
            model: 2
            delegate: Rectangle {
                required property int index
                property real lag: 0.075*(index+1)
                property real t: Math.max(0,queueFlight.progress-lag)
                property point position: queueFlight.pointAt(t)
                visible: queueFlight.inTransit && queueFlight.progress>lag
                width: index===0 ? 9 : 6; height: width; radius: width/2
                x: position.x-width/2; y: position.y-height/2
                color: win.accent
                opacity: (index===0 ? 0.40 : 0.18)*(1-queueFlight.progress*0.5)
            }
        }
        Rectangle {
            objectName: "queueFlightDot"
            property point position: queueFlight.pointAt(queueFlight.progress)
            visible: queueFlight.inTransit
            width: 18-9*queueFlight.progress; height: width; radius: width/2
            x: position.x-width/2; y: position.y-height/2
            color: win.accent
            border.width: 1; border.color: "#bdf9e6"
            Rectangle { anchors.centerIn: parent; width: parent.width+7; height: width; radius: width/2; color: "transparent"; border.color: win.accent; border.width: 1; opacity: 0.28 }
        }
        Rectangle {
            objectName: "queueFlightArrivalRing"
            property point position: queueFlight.pointAt(1)
            visible: queueFlight.landing
            width: 27+29*queueFlight.landingProgress; height: width; radius: width/2
            x: position.x-width/2; y: position.y-height/2
            color: "transparent"; border.color: win.accent; border.width: 1.6
            opacity: 0.8*(1-queueFlight.landingProgress)
        }
        SequentialAnimation {
            id: flightAnimation
            NumberAnimation { target: queueFlight; property: "progress"; from: 0; to: 1; duration: 560; easing.type: Easing.InOutQuad }
            ScriptAction { script: { queueFlight.inTransit=false; queueFlight.landing=true } }
            NumberAnimation { target: queueFlight; property: "landingProgress"; from: 0; to: 1; duration: 220; easing.type: Easing.OutCubic }
            ScriptAction { script: { queueFlight.landing=false; queueFlight.gameId="" } }
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        Rectangle {
            id: sidebar
            objectName: "mainSidebar"
            Layout.fillHeight: true
            Layout.preferredWidth: win.sidebarWidth
            Layout.minimumWidth: 0
            Layout.maximumWidth: win.sidebarWidth
            clip: true
            color: "#151a23"
            Rectangle { width: 1; height: parent.height; anchors.right: parent.right; color: win.border }
            ColumnLayout {
                anchors.top: parent.top; anchors.bottom: parent.bottom
                anchors.left: parent.left; anchors.topMargin: 17; anchors.bottomMargin: 17; anchors.leftMargin: 17
                width: 184
                spacing: 8

                RowLayout {
                    Layout.topMargin: 8
                    Layout.bottomMargin: 20
                    spacing: 10
                    Rectangle {
                        width: 44; height: 44; radius: 12
                        color: win.accent
                        Text { anchors.centerIn: parent; text: "A"; color: "#132e28"; font.pixelSize: 26; font.bold: true }
                    }
                    Column {
                        LabelText { text: "ANBERHUB"; font.pixelSize: 16; font.weight: Font.Bold; font.letterSpacing: 0.8 }
                        Caption { text: "LINK"; font.letterSpacing: 2; color: win.accent }
                    }
                }
                Repeater {
                    model: win.pages
                    delegate: Column {
                        id: groupEntry
                        required property var modelData
                        required property int index
                        Layout.fillWidth: true
                        Layout.preferredHeight: implicitHeight
                        spacing: 5
                        Caption {
                            visible: groupEntry.index===0 || groupEntry.index===2
                            text: groupEntry.index===0 ? "КОНСОЛЬ" : "КАТАЛОГ И СВЯЗЬ"
                            font.pixelSize: 10; font.letterSpacing: 1.1
                            leftPadding: 8; bottomPadding: 4
                        }
                        Rectangle {
                            id: nav
                            objectName: "nav_" + groupEntry.modelData.key
                            width: parent.width; height: 45; radius: 9
                            color: win.activePage === groupEntry.modelData.key ? "#294943" : navMouse.containsMouse ? "#222a36" : "transparent"
                            Behavior on color { ColorAnimation { duration: 180; easing.type: Easing.OutCubic } }
                            Rectangle { opacity: win.activePage === groupEntry.modelData.key ? 1 : 0; width: 3; height: 25; radius: 2; anchors.left: parent.left; anchors.verticalCenter: parent.verticalCenter; color: win.accent; Behavior on opacity { NumberAnimation { duration: 180 } } }
                            Row {
                                anchors.verticalCenter: parent.verticalCenter
                                anchors.left: parent.left; anchors.leftMargin: 13; spacing: 12
                                Image { readonly property bool iconLoaded: status===Image.Ready; objectName: "navIcon_" + groupEntry.modelData.key; source: "icons/" + groupEntry.modelData.icon + (win.activePage===groupEntry.modelData.key ? "-active" : "") + ".svg"; width: 21; height: 21; sourceSize.width: 84; sourceSize.height: 84; smooth: true; anchors.verticalCenter: parent.verticalCenter }
                                Text { text: groupEntry.modelData.label; color: win.activePage === groupEntry.modelData.key ? win.ink : win.muted; font.pixelSize: 13; font.weight: win.activePage === groupEntry.modelData.key ? Font.DemiBold : Font.Normal; anchors.verticalCenter: parent.verticalCenter }
                            }
                            MouseArea { id: navMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: win.page = groupEntry.modelData.key }
                        }
                    }
                }
                Item { Layout.fillHeight: true }
                Panel {
                    visible:win.page!=="device"; Layout.fillWidth: true; Layout.preferredHeight: services.deviceState==="busy"?104:90
                    Column {
                        anchors.fill: parent; anchors.margins: 12; spacing: 9
                        RowLayout {
                            width:parent.width; spacing:8
                            Image { objectName:"deviceStatusIcon"; source:services.deviceState==="scanned"?"icons/check-active.svg":"icons/gamepad-2.svg"; Layout.preferredWidth:16; Layout.preferredHeight:16; sourceSize.width:48; sourceSize.height:48 }
                            LabelText {
                                objectName:"sidebarDeviceTitle"; Layout.fillWidth:true; font.weight:Font.DemiBold
                                text:services.deviceState==="busy"?(services.deviceTarget.kind?"Обновление библиотеки":services.deviceProgress.total>0?"Чтение библиотеки":"Подключение консоли"):
                                     services.deviceState==="scanned"?((services.deviceTarget.firmware==="knulli"?"KNULLI":services.deviceTarget.firmware==="muos"?"muOS":"Консоль")+" · "+(services.deviceTarget.kind==="adb"?"USB":services.deviceTarget.kind==="sd"?"SD":"Wi-Fi")):
                                     services.deviceState==="stale"?"Снимок устарел":"Нет подключения"
                            }
                        }
                        ScanTrack { objectName:"sidebarScanTrack"; visible:services.deviceState==="busy"; width:parent.width; active:visible; completed:services.deviceProgress.done || 0; total:services.deviceProgress.total || 0 }
                        LinkButton { objectName:"sidebarDevices"; text:"Устройства"; width:parent.width; onClicked:win.page="device" }
                    }
                }
            }
        }

        ColumnLayout {
            Layout.fillWidth: true; Layout.fillHeight: true
            spacing: 0
            Rectangle {
                Layout.fillWidth: true; Layout.preferredHeight: 70
                color: "#151a23"
                Rectangle { height: 1; width: parent.width; anchors.bottom: parent.bottom; color: win.border }
                RowLayout {
                    anchors.fill: parent; anchors.leftMargin: 28; anchors.rightMargin: 12; spacing: 10
                    LinkButton {
                        id: menuToggle
                        objectName: "sidebarToggle"
                        visible: win.canHideSidebar
                        property string hint: win.sidebarHidden ? "Показать боковое меню (Ctrl+B)" : "Скрыть боковое меню (Ctrl+B)"
                        text: ""
                        Accessible.name: hint
                        hoverEnabled: true
                        implicitHeight: 34; implicitWidth: 40
                        leftPadding: 8; rightPadding: 8
                        topPadding: 6; bottomPadding: 6
                        contentItem: Canvas {
                            objectName: "animatedSidebarIcon"
                            readonly property real collapseProgress: Math.max(0, Math.min(1, 1-win.sidebarWidth/218))
                            onCollapseProgressChanged: requestPaint()
                            onWidthChanged: requestPaint()
                            onHeightChanged: requestPaint()
                            onPaint: {
                                const ctx=getContext("2d"); ctx.reset()
                                ctx.clearRect(0,0,width,height)
                                const progress=collapseProgress, unit=Math.min(width,height)/24
                                ctx.translate((width-24*unit)/2,(height-24*unit)/2); ctx.scale(unit,unit)
                                const divider=9-3*progress
                                const red=Math.round(150-32*progress), green=Math.round(166+63*progress), blue=Math.round(185+11*progress)
                                const ink="rgb("+red+","+green+","+blue+")"
                                ctx.lineWidth=2; ctx.lineCap="round"; ctx.lineJoin="round"; ctx.strokeStyle=ink
                                ctx.beginPath(); ctx.moveTo(5,3); ctx.lineTo(19,3); ctx.quadraticCurveTo(21,3,21,5); ctx.lineTo(21,19); ctx.quadraticCurveTo(21,21,19,21); ctx.lineTo(5,21); ctx.quadraticCurveTo(3,21,3,19); ctx.lineTo(3,5); ctx.quadraticCurveTo(3,3,5,3); ctx.closePath()
                                ctx.save();ctx.clip();ctx.fillStyle=ink;ctx.globalAlpha=0.19*(1-progress);ctx.fillRect(3,3,divider-3,18);ctx.restore()
                                ctx.stroke()
                                ctx.beginPath(); ctx.moveTo(divider,3); ctx.lineTo(divider,21); ctx.stroke()
                                ctx.save(); ctx.translate(14.5+0.5*progress,12); ctx.rotate(Math.PI*progress)
                                ctx.beginPath();ctx.moveTo(1.5,3);ctx.lineTo(-1.5,0);ctx.lineTo(1.5,-3);ctx.stroke();ctx.restore()
                            }
                        }
                        onClicked: win.sidebarHidden=!win.sidebarHidden
                        SmoothTip { visible: menuToggle.hovered; text: menuToggle.hint }
                    }
                    LabelText { text:win.page==="local" ? (win.localSelected.title || "Игра") : win.page==="port" ? (win.selected.title || "Порт") : win.titles[win.page]; font.pixelSize: 15; font.weight: Font.DemiBold; Layout.leftMargin: win.canHideSidebar ? 7 : 0 }
                    Item { Layout.fillWidth: true }

                    LinkButton {
                        id: downloadHeader
                        objectName: "downloadHeaderButton"
                        text: ""
                        Accessible.name: "Загрузки" + (queue.count ? ": " + queue.count : "")
                        hoverEnabled: true
                        implicitHeight: 38; implicitWidth: 42
                        leftPadding: 8; rightPadding: 8; topPadding: 7; bottomPadding: 7
                        contentItem: Image {
                            id: downloadHeaderIcon
                            source: queueFlight.landing ? "icons/download-active.svg" : "icons/download.svg"
                            scale: queueFlight.iconScale
                            fillMode: Image.PreserveAspectFit; sourceSize.width: 96; sourceSize.height: 96; smooth: true
                        }
                        onClicked: win.page="downloads"
                        Rectangle {
                            id: downloadBadge
                            z: 20
                            objectName: "downloadBadge"
                            visible: win.displayedQueueCount>0
                            scale: queueFlight.landing ? 1+0.20*Math.sin(Math.PI*queueFlight.landingProgress) : 1
                            x: 2; y: downloadHeader.height - height - 1
                            width: 18; height: 18; radius: 9
                            color: win.accent; border.color: "#151a23"; border.width: 1
                            Text { objectName: "downloadBadgeLabel"; anchors.centerIn: parent; text: win.displayedQueueCount>=10 ? "9+" : String(win.displayedQueueCount); color: "#102e26"; font.pixelSize: 9; font.weight: Font.Bold }
                        }
                        SmoothTip { visible:downloadHeader.hovered; text:win.displayedQueueCount ? "В очереди: "+win.displayedQueueCount : "Загрузки и операции" }
                    }

                }
            }

            ScrollView {
                id: scroll
                objectName: "marketScroll"
                background: Rectangle {
                    id: ambientBackdrop
                    objectName: "ambientBackdrop"
                    gradient: Gradient {
                        orientation: Gradient.Horizontal
                        GradientStop { position: 0; color: win.backdropPalette.left }
                        GradientStop { position: 1; color: win.backdropPalette.right }
                    }
                }
                Layout.fillWidth: true; Layout.fillHeight: true
                clip: true
                contentWidth: availableWidth
                ScrollBar.horizontal.policy: ScrollBar.AlwaysOff
                ScrollBar.vertical: ScrollBar { width: 10; policy: ScrollBar.AsNeeded; background: Rectangle { color: "#151a23" } contentItem: Rectangle { radius: 5; color: "#475666" } }

                Column {
                    id: content
                    transform: Translate { id: contentShift; x: 0 }
                    width: scroll.availableWidth
                    spacing: 20
                    topPadding: 23; bottomPadding: 28
                    leftPadding: 28; rightPadding: 28
                    property real inner: width - leftPadding - rightPadding

                    Column {
                        visible:win.page!=="port" && win.page!=="local"
                        width: content.inner
                        spacing: 7
                        Text { text: win.titles[win.page]; color: win.ink; font.pixelSize: 32; font.weight: Font.Bold }
                        Caption { visible: win.page!=="downloads"; text: win.descriptions[win.page]; font.pixelSize: 14; width: parent.width }
                    }
                    Column {
                        visible: win.page==="market"
                        width: content.inner; spacing: 18
                        Panel {
                            objectName: "marketHero"
                            width: parent.width; height: 174
                            gradient: Gradient {
                                orientation: Gradient.Horizontal
                                GradientStop { position: 0; color: win.backdropPalette.hero1 }
                                GradientStop { position: 0.53; color: win.backdropPalette.hero2 }
                                GradientStop { position: 1; color: win.backdropPalette.hero3 }
                            }
                            Canvas {
                                id: bannerPattern
                                objectName: "bannerPattern"
                                anchors.fill: parent
                                property string design: win.bannerTexture
                                visible: design!=="none"
                                onDesignChanged: requestPaint()
                                onWidthChanged: requestPaint()
                                onHeightChanged: requestPaint()
                                onVisibleChanged: requestPaint()
                                onPaint: {
                                    const ctx=getContext("2d"); ctx.clearRect(0,0,width,height)
                                    if(design==="none" || width<=0 || height<=0) return
                                    const radius=15
                                    ctx.save()
                                    ctx.beginPath(); ctx.moveTo(radius,0); ctx.lineTo(width-radius,0); ctx.quadraticCurveTo(width,0,width,radius); ctx.lineTo(width,height-radius); ctx.quadraticCurveTo(width,height,width-radius,height); ctx.lineTo(radius,height); ctx.quadraticCurveTo(0,height,0,height-radius); ctx.lineTo(0,radius); ctx.quadraticCurveTo(0,0,radius,0); ctx.closePath(); ctx.clip()
                                    const mixed=design.indexOf("mixed")===0
                                    const pitch=design==="mixed-spaced"?74:design==="mixed-balanced"?74:design==="micro"?40:mixed?59:78
                                    const size=design==="mixed-large" || design==="mixed-balanced"?26:design==="micro"?13:mixed?21:27
                                    ctx.strokeStyle=design==="micro"?"rgba(136,153,172,0.14)":"rgba(136,153,172,0.19)"
                                    ctx.lineWidth=design==="micro"?1:1.35
                                    ctx.lineCap="round";ctx.lineJoin="round"
                                    function ring(x,y,r){ctx.beginPath();ctx.arc(x,y,r,0,Math.PI*2);ctx.stroke()}
                                    function dpad(s) {
                                        const a=s*0.22,b=s*0.5
                                        ctx.beginPath();ctx.moveTo(-a,-b);ctx.lineTo(a,-b);ctx.lineTo(a,-a);ctx.lineTo(b,-a);ctx.lineTo(b,a);ctx.lineTo(a,a);ctx.lineTo(a,b);ctx.lineTo(-a,b);ctx.lineTo(-a,a);ctx.lineTo(-b,a);ctx.lineTo(-b,-a);ctx.lineTo(-a,-a);ctx.closePath();ctx.stroke()
                                    }
                                    function cluster(s) {const r=s*0.15,d=s*0.31;ring(0,-d,r);ring(d,0,r);ring(0,d,r);ring(-d,0,r)}
                                    function analog(s){ring(0,0,s*.43);ring(0,0,s*.23)}
                                    function pill(s) { const x=-s*.48,y=-s*.17,w=s*.96,h=s*.34,r=h/2;ctx.beginPath();ctx.moveTo(x+r,y);ctx.lineTo(x+w-r,y);ctx.quadraticCurveTo(x+w,y,x+w,y+r);ctx.quadraticCurveTo(x+w,y+h,x+w-r,y+h);ctx.lineTo(x+r,y+h);ctx.quadraticCurveTo(x,y+h,x,y+r);ctx.quadraticCurveTo(x,y,x+r,y);ctx.closePath();ctx.stroke() }
                                    // Only paint motifs intersecting the banner, even while the sidebar resizes it.
                                    const extent=Math.ceil(Math.sqrt(width*width+height*height)/(2*pitch))+2
                                    const halfW=width/2, halfH=height/2, c=Math.SQRT1_2, margin=size+2
                                    ctx.translate(halfW,halfH);ctx.rotate(-Math.PI/4)
                                    for(let row=-extent;row<=extent;row++) {
                                        const py=row*pitch, offset=mixed&&(Math.abs(row)%2)?pitch/2:0
                                        for(let col=-extent;col<=extent;col++) {
                                            const px=col*pitch+offset
                                            const localX=halfW+c*(px+py), localY=halfH+c*(py-px)
                                            if(localX < -margin || localX > width+margin || localY < -margin || localY > height+margin) continue
                                            ctx.save();ctx.translate(px,py)
                                            const n=Math.abs(row+col)% (mixed?4:2)
                                            if(n===0)dpad(size);else if(n===1)cluster(size);else if(n===2)analog(size);else pill(size)
                                            ctx.restore()
                                        }
                                    }
                                    ctx.restore()
                                }
                            }
                            Canvas {
                                id: consolePattern
                                z: 1
                                property color bodyColor: win.backdropPalette.illustration
                                property color screenColor: win.backdropPalette.hero1
                                property color contourColor: win.backdropPalette.outline
                                onBodyColorChanged: requestPaint()
                                onScreenColorChanged: requestPaint()
                                onContourColorChanged: requestPaint()
                                anchors.right: parent.right; anchors.rightMargin: 15
                                anchors.verticalCenter: parent.verticalCenter
                                width: 290; height: parent.height-24
                                visible: parent.width>820
                                property string variant: win.consoleIllustration
                                onVariantChanged: requestPaint()
                                onWidthChanged: requestPaint()
                                onHeightChanged: requestPaint()
                                onPaint: {
                                    const ctx=getContext("2d"); ctx.clearRect(0,0,width,height)
                                    ctx.lineWidth=1.5; ctx.strokeStyle=win.backdropPalette.outline; ctx.fillStyle=win.backdropPalette.illustration
                                    function rounded(x,y,w,h,r,fill) {
                                        ctx.beginPath(); ctx.moveTo(x+r,y); ctx.lineTo(x+w-r,y); ctx.quadraticCurveTo(x+w,y,x+w,y+r); ctx.lineTo(x+w,y+h-r); ctx.quadraticCurveTo(x+w,y+h,x+w-r,y+h); ctx.lineTo(x+r,y+h); ctx.quadraticCurveTo(x,y+h,x,y+h-r); ctx.lineTo(x,y+r); ctx.quadraticCurveTo(x,y,x+r,y); ctx.closePath(); if(fill){ctx.fillStyle=fill;ctx.fill()} ctx.stroke()
                                    }
                                    function cross(cx,cy,s) {
                                        const a=s*0.24, b=s*0.5
                                        ctx.beginPath(); ctx.moveTo(cx-a,cy-b); ctx.lineTo(cx+a,cy-b); ctx.lineTo(cx+a,cy-a); ctx.lineTo(cx+b,cy-a); ctx.lineTo(cx+b,cy+a); ctx.lineTo(cx+a,cy+a); ctx.lineTo(cx+a,cy+b); ctx.lineTo(cx-a,cy+b); ctx.lineTo(cx-a,cy+a); ctx.lineTo(cx-b,cy+a); ctx.lineTo(cx-b,cy-a); ctx.lineTo(cx-a,cy-a); ctx.closePath(); ctx.fill(); ctx.stroke()
                                    }
                                    function circle(cx,cy,r,label) {
                                        ctx.beginPath(); ctx.arc(cx,cy,r,0,Math.PI*2); ctx.fill(); ctx.stroke()
                                        if(label){ctx.save();ctx.fillStyle=win.backdropPalette.outline;ctx.font=Math.max(9,Math.round(r*0.9))+"px sans-serif";ctx.textAlign="center";ctx.textBaseline="middle";ctx.fillText(label,cx,cy);ctx.restore()}
                                    }
                                    function cluster(cx,cy,d,r,letters) {
                                        circle(cx,cy-d,r,letters?"X":""); circle(cx+d,cy,r,letters?"A":""); circle(cx,cy+d,r,letters?"B":""); circle(cx-d,cy,r,letters?"Y":"")
                                    }
                                    ctx.globalAlpha=0.78
                                    if(variant==="slate") {
                                        ctx.globalAlpha=1
                                        rounded(17,21,254,108,24,bodyColor)
                                        rounded(81,35,126,79,8,screenColor)
                                        ctx.fillStyle=screenColor
                                        cross(50,66,34); cluster(236,66,14,7,false)
                                        circle(51,103,10,""); circle(236,103,10,"")
                                        rounded(104,8,79,8,4,bodyColor)
                                    } else if(variant==="mist") {
                                        ctx.globalAlpha=0.53
                                        for(let row=0; row<3; row++){
                                            for(let col=0; col<4; col++){
                                                const x=35+col*69, y=27+row*47
                                                if((row+col)%2===0) cross(x,y,25); else cluster(x,y,7,3.8,false)
                                            }
                                        }
                                    } else {
                                        cross(70,75,71)
                                        circle(135,104,14,"")
                                        cluster(213,73,28,16,true)
                                        rounded(111,13,39,9,4)
                                    }
                                    ctx.globalAlpha=1
                                }
                            }
                            Column {
                                z: 2
                                anchors.left: parent.left; anchors.leftMargin: 24; anchors.verticalCenter: parent.verticalCenter
                                width: parent.width - (parent.width>820?310:48); spacing: 10
                                Text { text: "ИГРЫ БЕЗ ГРАНИЦ"; color: win.accent; font.letterSpacing: 2; font.pixelSize: 11; font.weight: Font.DemiBold }
                                Text { text: "Твоя консоль. Твой каталог."; color: win.ink; font.pixelSize: 27; font.weight: Font.Bold; width: parent.width; wrapMode: Text.Wrap }
                                Text { text: "Устанавливай порты, добавляй игровые файлы и управляй библиотекой."; color: "#b8c6d2"; width: parent.width; font.pixelSize: 13; wrapMode: Text.WordWrap }
                                LinkButton {
                                    id: heroBridge
                                    objectName: "heroBridgeButton"
                                    text: "Открыть Steam Bridge"; primary: true
                                    contentItem: Row {
                                        spacing: 8
                                        Text { text: heroBridge.text; font: heroBridge.font; color: "#112821"; anchors.verticalCenter: parent.verticalCenter }
                                        Image { objectName: "heroBridgeArrow"; readonly property bool iconLoaded: status===Image.Ready; source: "icons/arrow-left-primary.svg"; rotation: 180; width: 15; height: 15; sourceSize.width: 60; sourceSize.height: 60; smooth: true; anchors.verticalCenter: parent.verticalCenter }
                                    }
                                    onClicked: win.page = "steam"
                                }
                            }
                        }
                        RowLayout {
                            width: parent.width; spacing: 8
                            Flow {
                                id: marketSourceFlow
                                Layout.fillWidth:true; Layout.minimumWidth:0
                                spacing:8
                                Repeater {
                                    model: ["Все","PortMaster","OldBits","RomsFun","By Developer","Отслеживаемые"]
                                    delegate: LinkButton {
                                        required property string modelData
                                        required property int index
                                        objectName: "marketSource_" + index
                                        text: modelData
                                        selected: win.source===modelData
                                        onClicked: win.changeCatalogView(gridTween.running ? win.pendingGridMode : win.gridMode, gridTween.running ? win.pendingReadyOnly : win.readyOnly, modelData)
                                    }
                                }
                            }
                            Caption { objectName:"marketResultCount"; text: win.source==="RomsFun" ? win.romsfunCountLabel() : win.catalogCountLabel(win.result.total); color: win.accent; opacity: marketGrid.opacity; Layout.alignment:Qt.AlignVCenter }
                        }
                        RowLayout {
                            objectName: "romsfunPlatformBar"
                            visible: win.source==="RomsFun" && services.romsfunPlatforms.length>0
                            width: parent.width; spacing: 10
                            ComboBox {
                                id: rfPlatform
                                objectName: "romsfunPlatform"
                                model: services.romsfunPlatforms
                                textRole: "title"; valueRole: "slug"
                                currentIndex: services.romsfunPlatforms.findIndex(p=>p.slug===services.romsfunSelected)
                                Layout.fillWidth: true; Layout.preferredHeight: 40
                                enabled: services.romsfunState!=="busy"
                                font.pixelSize: 13
                                leftPadding: 13; rightPadding: 32
                                contentItem: Text { text: "Платформа: "+(services.romsfunPlatforms.find(p=>p.slug===services.romsfunSelected)?.title || rfPlatform.displayText); font: rfPlatform.font; color: win.ink; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight }
                                indicator: Image { x: rfPlatform.width-27; y:(rfPlatform.height-height)/2; width:17; height:17; source:"icons/chevron-right.svg"; rotation:90; sourceSize.width:68; sourceSize.height:68 }
                                background: Rectangle { radius: 9; color: "#1a222e"; border.color: rfPlatform.popup.visible ? win.accent : win.border }
                                delegate: ItemDelegate {
                                    required property int index
                                    required property var modelData
                                    width: rfPlatform.width-12; height: 36
                                    contentItem: Text { text: modelData.title; color: hovered || highlighted ? win.accent : win.ink; verticalAlignment: Text.AlignVCenter; elide: Text.ElideRight; font.pixelSize: 13 }
                                    background: Rectangle { radius: 6; color: parent.hovered || parent.highlighted ? "#263b42" : "transparent"; Behavior on color { ColorAnimation { duration: 120 } } }
                                    highlighted: rfPlatform.highlightedIndex===index
                                }
                                popup: Popup {
                                    y: rfPlatform.height+5; width: rfPlatform.width
                                    implicitHeight: Math.min(contentItem.implicitHeight+12,300)
                                    padding: 6
                                    background: Rectangle { radius:10; color:"#1a222e"; border.color:win.border }
                                    contentItem: ListView { clip:true; implicitHeight:contentHeight; model:rfPlatform.popup.visible ? rfPlatform.delegateModel : null; currentIndex:rfPlatform.highlightedIndex; ScrollBar.vertical: ScrollBar{} }
                                    enter: Transition { NumberAnimation { property:"opacity"; from:0; to:1; duration:150 } }
                                    exit: Transition { NumberAnimation { property:"opacity"; from:1; to:0; duration:100 } }
                                }
                                onActivated: { let requested=currentValue; win.query=""; search.clear(); services.loadRomsfun(requested,1); currentIndex=Qt.binding(function(){return services.romsfunPlatforms.findIndex(p=>p.slug===services.romsfunSelected)}) }
                            }
                            LinkButton {
                                id:rfPrev; objectName:"romsfunPrevious"; text:""; Accessible.name:"Предыдущая страница"; hoverEnabled:true
                                enabled:services.romsfunState!=="busy" && services.romsfunPage>1
                                implicitWidth:38; implicitHeight:38; leftPadding:9; rightPadding:9; topPadding:9; bottomPadding:9
                                contentItem:Image { source:"icons/arrow-left.svg"; fillMode:Image.PreserveAspectFit; sourceSize.width:80; sourceSize.height:80; opacity:rfPrev.enabled?1:0.42 }
                                onClicked:services.loadRomsfun(services.romsfunSelected,services.romsfunPage-1)
                                SmoothTip { visible:rfPrev.hovered; text:"Предыдущая страница" }
                            }
                            Caption { objectName:"romsfunPageLabel"; text: "Стр. "+(services.romsfunState==="busy" && services.romsfunPendingPage>0 ? services.romsfunPendingPage : services.romsfunPage); color:win.accent }
                            LinkButton {
                                id:rfNext; objectName:"romsfunNext"; text:""; Accessible.name:"Следующая страница"; hoverEnabled:true
                                enabled:services.romsfunState!=="busy" && services.romsfunHasNext
                                implicitWidth:38; implicitHeight:38; leftPadding:9; rightPadding:9; topPadding:9; bottomPadding:9
                                contentItem:Image { source:"icons/arrow-left.svg"; rotation:180; fillMode:Image.PreserveAspectFit; sourceSize.width:80; sourceSize.height:80; opacity:rfNext.enabled?1:0.42 }
                                onClicked:services.loadRomsfun(services.romsfunSelected,services.romsfunPage+1)
                                SmoothTip { visible:rfNext.hovered; text:"Следующая страница" }
                            }
                            LinkButton {
                                id:rfReload; objectName:"romsfunReload"; text:""; Accessible.name:"Обновить"; hoverEnabled:true
                                enabled:services.romsfunState!=="busy"
                                implicitWidth:38; implicitHeight:38; leftPadding:9; rightPadding:9; topPadding:9; bottomPadding:9
                                contentItem:Image {
                                    source:"icons/refresh-cw.svg"; mirror:true; fillMode:Image.PreserveAspectFit; sourceSize.width:80; sourceSize.height:80
                                    RotationAnimation on rotation { running:services.romsfunState==="busy" && rfReload.visible; from:0; to:360; duration:850; loops:Animation.Infinite }
                                }
                                onClicked:services.checkRomsfun()
                                SmoothTip { visible:rfReload.hovered; text:"Обновить" }
                            }
                            ColumnLayout {
                                objectName:"romsfunAvailabilityIndicator"
                                visible:services.romsfunHasCommittedPage
                                Layout.preferredWidth:112; Layout.minimumWidth:112; Layout.maximumWidth:112; spacing:4
                                readonly property bool checking:details.availabilityPageState==="running" || details.availabilityPageState==="cancelling"
                                readonly property int known:services.romsfunGames.filter(g=>details.availabilityInspectedIds.includes(g.id)).length
                                readonly property bool paused:details.availabilityPageState==="stopped" && known<services.romsfunGames.length
                                HoverHandler { id:availabilityHover }
                                SmoothTip { visible:availabilityHover.hovered; text:details.availabilityPageMessage || "Проверка наличия ROM у источника" }
                                Caption {
                                    text:parent.checking?"Проверка "+details.availabilityPageDone+"/"+details.availabilityPageTotal:(parent.paused?"Пауза ":"Проверено ")+parent.known+"/"+services.romsfunGames.length
                                    Layout.fillWidth:true; color:parent.checking?win.accent:parent.paused?"#d5b989":win.muted; font.pixelSize:11
                                }
                                ScanTrack { Layout.fillWidth:true; active:parent.checking; completed:parent.checking?details.availabilityPageDone:parent.known; total:parent.checking?details.availabilityPageTotal:services.romsfunGames.length }
                            }
                        }
                        RowLayout {
                            width: parent.width; spacing: 10
                            TextField {
                                id: search
                                objectName: "marketSearch"
                                Layout.fillWidth: true
                                Layout.preferredHeight: 42
                                placeholderText: win.source==="RomsFun" ? "Поиск по текущей странице..." : "Поиск игр и портов..."
                                placeholderTextColor: "#78889d"
                                color: win.ink; font.pixelSize: 13
                                selectionColor: "#38796b"
                                padding: 12
                                verticalAlignment: TextInput.AlignVCenter
                                background: Rectangle { radius: 10; color: "#1a222e"; border.color: search.activeFocus ? win.accent : win.border }
                                onTextChanged: { win.query=text; win.limit=win.catalogPageSize }
                            }

                            LinkButton {
                                id:filterToggle
                                objectName:"catalogFilterButton"
                                visible:win.source!=="By Developer"
                                implicitWidth:42; implicitHeight:42; hoverEnabled:true
                                text:""; Accessible.name:"Фильтры каталога"; selected:win.catalogFilterKeys.length>0 || filterMenu.visible
                                scale:1; leftPadding:10; rightPadding:10; topPadding:10; bottomPadding:10
                                contentItem:Image { source:filterToggle.selected?"icons/filter-active.svg":"icons/filter.svg"; fillMode:Image.PreserveAspectFit; sourceSize.width:88; sourceSize.height:88 }
                                Rectangle {
                                    visible:win.catalogFilterKeys.length>0; width:15; height:15; radius:8; color:win.accent
                                    anchors.right:parent.right; anchors.top:parent.top; anchors.rightMargin:2; anchors.topMargin:2
                                    Text { anchors.centerIn:parent; text:win.catalogFilterKeys.length>9?"9+":win.catalogFilterKeys.length; font.pixelSize:9; font.weight:Font.Bold; color:"#112821" }
                                }
                                onClicked:{
                                    if(filterMenu.visible){filterMenu.close();return}
                                    filterMenu.groups=win.filterMenuGroups()
                                    filterMenu.keys=((win.pendingFilterSelections || win.filterSelections)[win.source] || []).slice()
                                    filterMenu.openAnchored()
                                }
                                SmoothTip { visible:filterToggle.hovered && !filterMenu.visible; text:"Фильтры" }
                                Popup {
                                    id:filterMenu; objectName:"catalogFilterMenu"
                                    parent:filterToggle; width:300; padding:10; modal:false
                                    property var groups:[]
                                    property var keys:[]
                                    property real anchoredY:filterToggle.height+5
                                    readonly property int rows:groups.reduce((n,g)=>n+g.options.length,0)
                                    x:filterToggle.width-width; y:anchoredY
                                    height:Math.min(390,((win.source==="RomsFun")?147:(win.source==="Все" || win.source==="Отслеживаемые")?88:63)+groups.length*23+rows*30)
                                    closePolicy:Popup.CloseOnEscape | Popup.CloseOnPressOutside
                                    function openAnchored() {
                                        const point=filterToggle.mapToItem(win.contentItem,0,filterToggle.height)
                                        anchoredY=point.y+height+6<=win.contentItem.height ? filterToggle.height+5 : -height-5
                                        open()
                                    }
                                    function toggle(key) {
                                        keys=keys.includes(key)?keys.filter(x=>x!==key):keys.concat([key])
                                        win.queueCatalogFilters(keys)
                                    }
                                    background:Panel { radius:12; color:"#202a36"; border.color:"#405465" }
                                    enter:Transition { NumberAnimation { property:"opacity"; from:0; to:1; duration:145; easing.type:Easing.OutCubic } }
                                    exit:Transition { NumberAnimation { property:"opacity"; to:0; duration:100 } }
                                    contentItem:ColumnLayout {
                                        spacing:6
                                        RowLayout {
                                            Layout.fillWidth:true; spacing:6
                                            LabelText { text:"Фильтры"; Layout.fillWidth:true; font.pixelSize:15; font.weight:Font.Bold }
                                            LinkButton { objectName:"clearCatalogFilters"; text:"Сбросить"; implicitHeight:29; font.pixelSize:11; enabled:filterMenu.keys.length>0; onClicked:{filterMenu.keys=[];win.queueCatalogFilters([])} }
                                        }
                                        Caption {
                                            visible:win.source==="RomsFun" || win.source==="Все" || win.source==="Отслеживаемые"
                                            text:win.source==="RomsFun"?"Статусы текущей страницы проверяются автоматически; можно повторить проверку.":win.source==="Все"?"RomsFun: только загруженные страницы.":"Статусы по уже проверенным данным."
                                            Layout.fillWidth:true; font.pixelSize:10; wrapMode:Text.WordWrap; elide:Text.ElideNone
                                        }
                                        RowLayout {
                                            visible:win.source==="RomsFun"; Layout.fillWidth:true; spacing:6
                                            LinkButton {
                                                objectName:"checkRomsfunAvailabilityPage"; text:details.availabilityPageState==="running"?"Остановить":"Проверить страницу"
                                                implicitHeight:30; font.pixelSize:11
                                                enabled:details.availabilityPageState==="running" || (details.availabilityPageState!=="cancelling" && services.romsfunGames.length>0 && services.romsfunState!=="busy" && !win.catalogNetwork.offline)
                                                onClicked:details.availabilityPageState==="running"?details.cancelAvailabilityPage():details.checkAvailabilityPage(services.romsfunGames.slice(0,12))
                                            }
                                            Caption { text:details.availabilityPageTotal>0?details.availabilityPageDone+"/"+details.availabilityPageTotal:""; color:win.accent; Layout.fillWidth:true }
                                            ScanTrack { visible:details.availabilityPageState==="running"; active:visible; completed:details.availabilityPageDone; total:details.availabilityPageTotal; Layout.preferredWidth:45 }
                                        }
                                        Caption {
                                            visible:win.source==="RomsFun" && (details.availabilityPageState==="stopped" || details.availabilityPageState==="cancelled")
                                            text:details.availabilityPageMessage
                                            color:"#d5b989"; font.pixelSize:10; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone
                                        }
                                        Rectangle { Layout.fillWidth:true; height:1; color:win.border }
                                        ScrollView {
                                            Layout.fillWidth:true; Layout.fillHeight:true; clip:true; contentWidth:availableWidth
                                            ScrollBar.horizontal.policy:ScrollBar.AlwaysOff
                                            ScrollBar.vertical: ScrollBar { width:6; policy:ScrollBar.AsNeeded; contentItem:Rectangle { radius:3; color:"#607484" } }
                                            Column {
                                                width:parent.availableWidth || filterMenu.width-22; spacing:5
                                                Repeater {
                                                    model:filterMenu.groups
                                                    delegate:Column {
                                                        id:filterGroup
                                                        required property var modelData
                                                        width:parent.width; spacing:2
                                                        Caption { text:filterGroup.modelData.label; color:win.accent; font.weight:Font.DemiBold; width:parent.width; topPadding:4 }
                                                        Repeater {
                                                            model:filterGroup.modelData.options
                                                            delegate:CheckBox {
                                                                id:filterCheck
                                                                required property var modelData
                                                                objectName:"catalogFilter_"+modelData.key
                                                                width:parent.width; height:28; leftPadding:25; rightPadding:4
                                                                checked:filterMenu.keys.includes(modelData.key)
                                                                onClicked:filterMenu.toggle(modelData.key)
                                                                indicator:Rectangle {
                                                                    x:3; y:(filterCheck.height-height)/2; width:17; height:17; radius:4
                                                                    border.color:filterCheck.checked?win.accent:"#526779"; color:filterCheck.checked?"#294842":"#182631"
                                                                    Image { anchors.centerIn:parent; width:13; height:13; source:"icons/check-active.svg"; visible:filterCheck.checked; sourceSize.width:52; sourceSize.height:52 }
                                                                }
                                                                contentItem:Text {
                                                                    text:filterCheck.modelData.label+((win.source==="Все"||win.source==="Отслеживаемые")?" · "+filterCheck.modelData.source:"")
                                                                    color:filterCheck.checked?win.accent:win.ink; font.pixelSize:12; elide:Text.ElideRight; verticalAlignment:Text.AlignVCenter
                                                                }
                                                                background:Rectangle { radius:5; color:filterCheck.hovered?"#2b3945":"transparent" }
                                                            }
                                                        }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                    Connections { target:win; function onSourceChanged(){filterMenu.close()} function onPageChanged(){filterMenu.close()} function onWidthChanged(){filterMenu.close()} function onHeightChanged(){filterMenu.close()} }
                                    Connections { target:scroll.contentItem; function onContentYChanged(){if(filterMenu.visible)filterMenu.close()} }
                                }
                            }

                        }
                        RowLayout {
                            width: parent.width; spacing: 7
                            LabelText { text: (win.query || win.catalogFilterKeys.length) ? "Результаты фильтрации" : win.source==="RomsFun" ? "Каталог игр" : "Каталог портов"; font.pixelSize: 20; font.weight: Font.Bold }
                            Item { Layout.fillWidth: true }
                            Repeater {
                                model: [{n:1,tip:"Список"}, {n:2,tip:"2 карточки в ряд"}, {n:4,tip:"4 карточки в ряд"}, {n:8,tip:"8 карточек в ряд"}]
                                delegate: LinkButton {
                                    id: viewButton
                                    required property var modelData
                                    objectName: "gridMode_" + modelData.n
                                    property string hint: modelData.tip
                                    hoverEnabled: true
                                    HoverHandler { id: viewHover; acceptedDevices: PointerDevice.Mouse }
                                    text: ""
                                    Accessible.name: hint
                                    selected: win.gridMode===modelData.n
                                    implicitHeight: 34
                                    implicitWidth: 42
                                    leftPadding: 6; rightPadding: 6
                                    topPadding: 5; bottomPadding: 5
                                    onClicked: win.changeCatalogView(modelData.n, gridTween.running ? win.pendingReadyOnly : win.readyOnly, gridTween.running ? win.pendingSource : win.source)
                                    contentItem: Canvas {
                                        id: glyph
                                        property color glyphColor: viewButton.selected ? win.accent : win.muted
                                        onGlyphColorChanged: requestPaint()
                                        onWidthChanged: requestPaint()
                                        onHeightChanged: requestPaint()
                                        onPaint: {
                                            const ctx=getContext("2d")
                                            ctx.clearRect(0,0,width,height)
                                            ctx.fillStyle=glyphColor
                                            const n=viewButton.modelData.n
                                            const w=Math.min(28,width-2), h=Math.min(16,height-2)
                                            const x=(width-w)/2, y=(height-h)/2
                                            if(n===1) {
                                                for(let row=0; row<3; row++){
                                                    const ry=y+row*6
                                                    ctx.fillRect(x,ry,3,3)
                                                    ctx.fillRect(x+6,ry,w-6,3)
                                                }
                                            } else {
                                                const gap=n===8?1.1:2.5, cw=(w-(n-1)*gap)/n, ch=(h-3)/2
                                                for(let row=0; row<2; row++)
                                                    for(let col=0; col<n; col++)
                                                        ctx.fillRect(x+col*(cw+gap), y+row*(ch+3), cw, ch)
                                            }
                                        }
                                    }
                                    SmoothTip {
                                        id: layoutTooltip
                                        objectName: "gridTip_" + viewButton.modelData.n
                                        visible: viewButton.hovered || viewHover.hovered
                                        text: viewButton.hint
                                    }
                                }
                            }
                        }
                        Panel {
                            objectName: "romsfunUnavailable"
                            visible: !win.catalogNetwork.offline && win.source==="RomsFun" && (win.result.total===0 || services.romsfunState==="blocked" || services.romsfunState==="unavailable")
                            width: parent.width; height: romsfunBody.implicitHeight+32
                            color: "#182631"; opacity: marketGrid.opacity
                            Column {
                                id: romsfunBody
                                x:16; y:16; width:parent.width-32; spacing:12
                                LabelText { text: "RomsFun"; font.pixelSize: 20; font.weight: Font.Bold }
                                Text {
                                    width: parent.width; wrapMode: Text.WordWrap; color: win.muted; font.pixelSize:13
                                    text: services.romsfunState==="busy" ? "Проверяем доступность источника..." :
                                          services.romsfunState==="blocked" ? "Источник отклонил запрос (HTTP "+services.romsfunCode+"). "+(services.romsfunHasCommittedPage?"Показаны сохранённые результаты.":"Каталог пока недоступен.") :
                                          services.romsfunState==="complete" ? (services.romsfunTotal===0 ? "На этой платформе пока нет записей." : "Нет совпадений на текущей странице.") :
                                          services.romsfunState==="unavailable" ? (services.romsfunHasCommittedPage?"Не удалось обновить страницу. Показаны сохранённые результаты.":"Не удалось прочитать каталог: "+services.romsfunCode) :
                                          "Этот источник пока не загружен."
                                }
                                RowLayout {
                                    LinkButton { text: "Обновить каталог"; enabled: services.romsfunState!=="busy"; primary: true; onClicked: services.checkRomsfun() }
                                    LinkButton { text: "Открыть сайт"; onClicked: Qt.openUrlExternally("https://romsfun.com/") }
                                }
                            }
                        }
                        Panel {
                            id: catalogNetworkBanner
                            objectName: "catalogNetworkBanner"
                            visible: win.catalogNetwork.offline
                            width: parent.width
                            height: Math.max(92, offlineRow.implicitHeight+32)
                            color: "#182631"
                            RowLayout {
                                id: offlineRow
                                anchors.fill: parent; anchors.margins: 16; spacing: 15
                                Rectangle {
                                    Layout.preferredWidth: 48; Layout.preferredHeight: 48
                                    radius: 11; color: "#263440"
                                    Image {
                                        anchors.centerIn: parent
                                        source: "icons/wifi-off.svg"
                                        width: 26; height: 26
                                        sourceSize.width: 104; sourceSize.height: 104
                                    }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true; spacing: 5
                                    LabelText {
                                        text: "Нет сетевого подключения"
                                        font.pixelSize: 17; font.weight: Font.DemiBold
                                        Layout.fillWidth: true
                                    }
                                    Text {
                                        objectName: "catalogRetryCountdown"
                                        text: win.catalogNetwork.checking
                                            ? "Проверяем подключение…"
                                            : (win.result.total>0 ? "Сохранённые позиции доступны. " : "") +
                                              "Автоматический повтор через "+win.catalogNetwork.seconds+" с"
                                        color: win.muted; font.pixelSize: 13
                                        Layout.fillWidth: true; wrapMode: Text.WordWrap
                                    }
                                }
                                LinkButton {
                                    id: catalogReload
                                    objectName: "catalogRetryButton"
                                    text: ""
                                    Accessible.name: "Повторить сейчас"
                                    enabled: !win.catalogNetwork.checking; hoverEnabled: true
                                    Layout.preferredWidth: 42; Layout.preferredHeight: 42
                                    leftPadding: 11; rightPadding: 11; topPadding: 11; bottomPadding: 11
                                    contentItem: Image {
                                        source: "icons/refresh-cw.svg"
                                        mirror: true
                                        fillMode: Image.PreserveAspectFit
                                        sourceSize.width: 80; sourceSize.height: 80
                                        RotationAnimation on rotation {
                                            running: win.catalogNetwork.checking && catalogReload.visible
                                            loops: Animation.Infinite
                                            from: 0; to: 360; duration: 850
                                        }
                                    }
                                    onClicked: win.catalogNetwork.retry()
                                    SmoothTip { visible: catalogReload.hovered; text: "Повторить сейчас" }
                                }
                            }
                        }
                        Item {
                            width: parent.width
                            height: marketGrid.implicitHeight
                            clip: true
                        Grid {
                            id: marketGrid
                            objectName: "marketGrid"
                            width: parent.width
                            columns: win.gridMode
                            flow: Grid.LeftToRight
                            columnSpacing: win.gridMode===8 ? 7 : 13
                            rowSpacing: win.gridMode===8 ? 8 : 13
                            Repeater {
                                objectName: "marketCards"
                                model: win.result.items
                                delegate: Rectangle {
                                    id: card
                                    objectName: "catalogCard_" + card.modelData.id
                                    required property var modelData
                                    property bool listMode: win.gridMode===1
                                    property bool compact: win.gridMode===8
                                    property real tileWidth: (marketGrid.width - (marketGrid.columns-1)*marketGrid.columnSpacing)/marketGrid.columns
                                    property bool portraitHint: win.portraitSource(card.modelData.source)
                                    property bool posterGrid: !listMode && win.portraitSource(win.source) && win.portraitLayout==="poster"
                                    property bool editorialGrid: !listMode && !compact && win.portraitSource(win.source) && win.portraitLayout==="editorial"
                                    property real imageHeight: listMode ? 68 : editorialGrid ? 112 : posterGrid ? Math.round(Math.min(310,(tileWidth-(compact?12:16))*1.36)) : compact ? Math.round((tileWidth-12)*0.58) : win.gridMode===2 ? Math.min(190,Math.round((tileWidth-16)*0.45)) : Math.round((tileWidth-16)*0.48)

                                    width: tileWidth

                                    height: listMode ? 84 : editorialGrid ? imageHeight+16 : imageHeight + (compact ? 84 : 98)
                                    radius: compact ? 10 : 14
                                    color: cardMouse.containsMouse ? "#333a5758" : "#08000000"
                                    border.width: 1
                                    border.color: cardMouse.containsMouse ? "#70d9bf" : "#4d76909f"
                                    Behavior on border.color { ColorAnimation { duration: 140 } }
                                    Behavior on color { ColorAnimation { duration: 140 } }
                                    Rectangle {
                                        id: artBox
                                        x: card.compact ? 6 : 8
                                        y: x
                                        width: card.listMode ? ((card.portraitHint && win.portraitLayout!=="legacy") ? 50 : 121) : card.editorialGrid ? Math.min(92,Math.round(card.width*0.39)) : Math.max(1,card.width - 2*x)
                                        height: card.imageHeight
                                        radius: card.compact ? 6 : 10
                                        color: card.modelData.color
                                        clip: true
                                        ArtworkFrame {
                                            id: gameArt
                                            property bool refreshing: false
                                            anchors.fill: parent
                                            artwork: refreshing ? "" : card.modelData.art
                                            gameTitle: card.modelData.title; portraitHint: card.portraitHint
                                            onFailedChanged: if(failed && String(artwork).startsWith("https://"))
                                                win.catalogNetwork.observeImageFailure()
                                            Connections {
                                                target: win.catalogNetwork
                                                function onReloaded() {
                                                    if(gameArt.failed && String(gameArt.artwork).startsWith("https://")) {
                                                        gameArt.refreshing=true
                                                        Qt.callLater(function() { gameArt.refreshing=false })
                                                    }
                                                }
                                            }
                                        }
                                        Rectangle {
                                            anchors.bottom: parent.bottom; anchors.left: parent.left
                                            anchors.margins: card.compact ? 3 : 7
                                            radius: 5; height: card.compact ? 15 : 20
                                            width: Math.min(parent.width - 2*anchors.margins, srcText.implicitWidth+10)
                                            color: "#d918202a"
                                            Text { id: srcText; anchors.centerIn: parent; text: card.modelData.source; color: "#f5f8fc"; font.pixelSize: card.compact ? 8 : 10; font.weight: Font.DemiBold; width: parent.width-6; elide: Text.ElideRight; horizontalAlignment: Text.AlignHCenter }
                                        }
                                    }
                                    Column {
                                        id: gameText
                                        x: card.listMode || card.editorialGrid ? artBox.x+artBox.width+(card.editorialGrid?12:16) : (card.compact?7:12)
                                        y: card.listMode || card.editorialGrid ? Math.round((card.height-height)/2) : artBox.y+artBox.height+(card.compact?5:10)
                                        width: card.width-x-(card.listMode ? 150 : (card.compact?7:12))
                                        spacing: card.compact?4:7
                                        LabelText { width: parent.width; text: card.modelData.title; font.pixelSize: card.compact ? 11 : card.listMode ? 15 : 14; font.weight: Font.DemiBold; wrapMode: card.editorialGrid ? Text.WordWrap : Text.NoWrap; maximumLineCount: card.editorialGrid ? 3 : 1 }
                                        Caption { width: parent.width; text: card.modelData.bridge ? "Steam / GOG Bridge" : card.modelData.ready ? "Ready to Run" : card.modelData.kind; color: card.modelData.ready || card.modelData.bridge ? win.accent : win.muted; font.pixelSize: card.compact ? 9 : 12 }
                                        Caption { objectName: "catalogStatus_"+card.modelData.id; visible: !card.listMode; width: parent.width; text: !card.compact && win.hasSize(card.modelData) ? card.modelData.size+" · "+win.sourceStatus(card.modelData,false) : win.sourceStatus(card.modelData,card.compact); font.pixelSize: card.compact?9:11; color: win.statusColor(card.modelData) }
                                        Caption { objectName: "catalogSize_"+card.modelData.id; visible: card.compact && win.hasSize(card.modelData); width: parent.width; text: card.modelData.size; font.pixelSize: 9 }
                                    }
                                    Column {
                                        visible: card.listMode
                                        anchors.right: parent.right; anchors.rightMargin: 20
                                        anchors.verticalCenter: parent.verticalCenter; spacing: 5
                                        LabelText { visible: win.hasSize(card.modelData); text: card.modelData.size; color: win.ink; font.weight: Font.DemiBold; anchors.right: parent.right }
                                        Caption { text: win.sourceStatus(card.modelData,false); color:win.statusColor(card.modelData); anchors.right: parent.right }
                                    }
                                    MouseArea { id: cardMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: win.openGame(card.modelData) }
                                    FollowButton {
                                        objectName: "followCard_"+card.modelData.id
                                        game:card.modelData; buttonSize: card.compact ? 22 : 28
                                        x: artBox.x+artBox.width-width-5; y:artBox.y+5; z:5
                                        width:buttonSize; height:buttonSize
                                    }
                                }
                            }
                        }
                        }
                        Caption { visible: !win.catalogNetwork.offline && win.source!=="RomsFun" && win.result.total===0; opacity: marketGrid.opacity; text: win.source==="Отслеживаемые" && watchlist.ids.length===0 ? "Отмечайте порты сердечком, они появятся здесь." : "По заданным условиям игр не найдено." }
                        LinkButton { visible: win.result.total > win.limit && win.limit < 200; opacity: marketGrid.opacity; text: "Показать ещё"; width: parent.width; onClicked: win.limit=Math.min(200, win.limit+win.catalogPageSize) }
                    }

                    Column {
                        id: portPage
                        objectName: "portPage"
                        visible: win.page==="port"
                        width: content.inner
                        spacing: 14
                        RowLayout {
                            width: parent.width; spacing: 8
                            LinkButton {
                                id: backButton
                                objectName: "portBackButton"
                                text: ""
                                Accessible.name: "Назад"
                                hoverEnabled: true
                                implicitWidth: 38; implicitHeight: 34
                                leftPadding: 8; rightPadding: 8; topPadding: 6; bottomPadding: 6
                                contentItem: Image { source: "icons/arrow-left.svg"; fillMode: Image.PreserveAspectFit; sourceSize.width: 96; sourceSize.height: 96; smooth: true }
                                onClicked: win.backFromPort()
                                SmoothTip { visible: backButton.hovered; text: "Назад (Alt+←)" }
                            }
                            Caption { Layout.fillWidth: true; text: (win.returnPage==="steam" ? "Steam Bridge" : win.returnPage==="library" ? "Моя библиотека" : "Маркетплейс") + "  /  " + (win.selected.title || "") }
                        }
                        RowLayout {
                            width:parent.width; spacing:14
                            Text { text:win.selected.title || ""; color:win.ink; font.pixelSize:38; font.weight:Font.Bold; Layout.fillWidth:true; Layout.minimumWidth:0; wrapMode:Text.WordWrap }
                            FollowButton {
                                objectName:"followPort"; game:win.selected
                                buttonSize:38; Layout.preferredWidth:38; Layout.preferredHeight:38
                                Layout.alignment:Qt.AlignTop | Qt.AlignRight
                            }
                        }
                        Row {
                            spacing: 8
                            Rectangle { radius: 7; height: 27; width: sourceLabel.implicitWidth+24; color: "#28443e"
                                Text { id: sourceLabel; anchors.centerIn: parent; text: (win.selected.source || "ПОРТ").toUpperCase(); color: win.accent; font.pixelSize: 11; font.weight: Font.DemiBold }
                            }
                            Rectangle { radius: 7; height: 27; width: kindLabel.implicitWidth+24; color: "#253b38"
                                Text { id: kindLabel; anchors.centerIn: parent; text: win.selected.bridge ? "Требуются файлы" : (win.selected.kind || "Каталог"); color: win.accent; font.pixelSize: 11 }
                            }
                        }
                        Panel {
                            objectName:"bridgePortContext"
                            visible:win.returnPage==="steam" && win.selectedBridgeRow.catalogId===win.selected.id
                            width:parent.width; height:bridgePortBody.implicitHeight+24; color:"#192632"
                            RowLayout {
                                id:bridgePortBody; x:12; y:12; width:parent.width-24; spacing:12
                                ColumnLayout {
                                    Layout.fillWidth:true; spacing:5
                                    LabelText { text:win.selectedBridgeRow.store+" · "+(win.selectedBridgeRow.installed?"Оригинал найден на ПК":"Оригинал не установлен"); font.weight:Font.DemiBold; Layout.fillWidth:true }
                                    Caption { text:bridgePage.reasonLabel(win.selectedBridgeRow); color:win.selectedBridgeRow.transferReady?win.accent:"#d5b989"; wrapMode:Text.WordWrap; elide:Text.ElideNone; Layout.fillWidth:true }
                                    Caption { text:"ZIP порта и оригинальные файлы игры устанавливаются отдельно."; wrapMode:Text.WordWrap; elide:Text.ElideNone; Layout.fillWidth:true }
                                }
                                LinkButton { visible:win.selectedBridgeRow.matchState==="not_installed" && !!win.selectedBridgeRow.installUri; text:"Установить через Steam"; onClicked:bridgePage.installThroughSteam(win.selectedBridgeRow) }
                            }
                        }
                        Item {
                            id: dashboardColumns
                            objectName: "dashboardColumns"
                            width: parent.width; height: Math.max(dashboardLeft.implicitHeight, dashboardRight.implicitHeight)
                            property real rightWidth: Math.min(310, width*0.38)
                            property bool portraitHero: win.portraitSource(win.selected.source)
                            property bool splitHero: portraitHero && (win.portraitDetailLayout==="poster" || win.portraitDetailLayout==="editorial")
                            property int heroHeight: portraitHero && win.portraitDetailLayout==="poster" ? 344 : 286
                            property bool merged: win.portDetailsLayout==="merged"
                            property real lowerHeight: Math.max(228, infoColumn.implicitHeight+34, portInfo.implicitHeight+34)
                            Panel {
                                objectName: "mergedPortDetails"
                                visible: dashboardColumns.merged
                                y: dashboardColumns.heroHeight+14
                                width: parent.width; height: dashboardColumns.lowerHeight
                                radius: 14; color: "#182631"
                                Rectangle {
                                    objectName: "portDetailsDivider"
                                    x: dashboardLeft.width+7
                                    anchors.top: parent.top; anchors.bottom: parent.bottom
                                    anchors.topMargin: 16; anchors.bottomMargin: 16
                                    width: 1; color: "#2c3d48"
                                }
                            }
                            ColumnLayout {
                                id: dashboardLeft
                                objectName: "dashboardLeft"
                                anchors.left: parent.left; anchors.top: parent.top
                                width: parent.width-parent.rightWidth-14
                                height: implicitHeight
                                spacing: 14
                                Panel {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: dashboardColumns.heroHeight
                                    radius: 14
                                    color: "#192632"
                                    Column {
                                        anchors.fill: parent; anchors.margins: 12; spacing: 9
                                        Rectangle {
                                            width: parent.width; height: dashboardColumns.heroHeight-75; color: "#263c43"; radius: 10; clip: true
                                            ArtworkFrame {
                                                id: portArt
                                                x: dashboardColumns.splitHero ? 12 : 0; y: dashboardColumns.splitHero ? 12 : 0
                                                width: dashboardColumns.splitHero ? Math.min(parent.width*0.42,(parent.height-24)*0.72) : parent.width
                                                height: dashboardColumns.splitHero ? parent.height-24 : parent.height
                                                artwork: win.selected.art || ""; gameTitle: win.selected.title || ""
                                                portraitHint: dashboardColumns.portraitHero; detailFit:true; layoutMode: win.portraitDetailLayout
                                            }
                                            Rectangle { visible: dashboardColumns.splitHero; x: portArt.x+portArt.width+11; y:15; width:1; height:parent.height-30; color:"#3a4b56" }
                                            Column {
                                                visible: dashboardColumns.splitHero
                                                x: portArt.x+portArt.width+26; y: 19; width: Math.max(1,parent.width-x-16); spacing: 9
                                                Caption { text: win.selected.source==="RomsFun" ? "ОРИГИНАЛЬНАЯ ИГРА" : "ПОРТ ДЛЯ ARM"; color: win.accent; font.letterSpacing:1.2; width:parent.width }
                                                LabelText { text: win.selected.title || ""; width:parent.width; font.pixelSize: win.portraitDetailLayout==="poster"?22:19; font.weight:Font.Bold; wrapMode: Text.WordWrap; maximumLineCount:3; elide: Text.ElideRight }
                                                Caption { text: (win.selected.kind || "") + "   ·   "+(win.selected.status || ""); width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                                                Text { text: details.data.description || (win.selected.source==="RomsFun" ? "Карточка оригинальной игры из каталога." : "Обложка из официального каталога порта."); color:win.muted; font.pixelSize:13; width:parent.width; wrapMode:Text.WordWrap; maximumLineCount:win.portraitDetailLayout==="poster"?5:3; elide:Text.ElideRight; textFormat:Text.PlainText }
                                            }
                                        }
                                        Caption { text: win.selected.art ? "Обзор  ·  Изображение из локального каталога" : "Обложка пока отсутствует в локальном каталоге"; width: parent.width; font.pixelSize: 12 }
                                    }
                                }
                                Panel {
                                    Layout.fillWidth: true
                                    objectName: "portDetailsLeft"
                                    Layout.preferredHeight: dashboardColumns.lowerHeight
                                    radius: 14; color: dashboardColumns.merged ? "transparent" : "#182631"
                                    border.width: dashboardColumns.merged ? 0 : 1
                                    Column {
                                        id: infoColumn
                                        anchors.left: parent.left; anchors.right: parent.right; anchors.top: parent.top
                                        anchors.margins: 16; spacing: 12
                                        Row {
                                            width: parent.width; spacing: 10
                                            Repeater {
                                                model: [{id:"overview",label:"Обзор"},{id:"requirements",label:"Требования"},{id:"files",label:"Файлы"}]
                                                delegate: Button {
                                                    id: tab
                                                    required property var modelData
                                                    objectName: "portTab_" + modelData.id
                                                    text: modelData.label
                                                    implicitHeight: 38; implicitWidth: Math.max(65, tabText.implicitWidth+16)
                                                    hoverEnabled: true
                                                    background: Rectangle {
                                                        color: tab.hovered ? "#20343f" : "transparent"; radius: 7
                                                        Rectangle { anchors.bottom: parent.bottom; width: parent.width; height: 2; radius: 1; color: win.accent; opacity: portPage.activeTab===tab.modelData.id ? 1 : 0; Behavior on opacity { NumberAnimation { duration: 180 } } }
                                                        Behavior on color { ColorAnimation { duration: 160 } }
                                                    }
                                                    contentItem: Text { id: tabText; text: tab.text; color: portPage.activeTab===tab.modelData.id ? win.accent : win.muted; font.pixelSize: 14; font.weight: portPage.activeTab===tab.modelData.id ? Font.DemiBold : Font.Normal; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
                                                    onClicked: portPage.activeTab=modelData.id
                                                }
                                            }
                                        }
                                        Rectangle { width: parent.width; height: 1; color: "#2c3d48" }
                                        Column {
                                            objectName: "portOverviewContent"
                                            width: parent.width; spacing: 12
                                            visible: portPage.activeTab==="overview"
                                            LabelText { text: win.selected.source==="RomsFun" ? "Сведения об игре" : win.selected.source==="OldBits" ? "Сведения о порте" : win.selected.bridge ? "Порт требует оригинальные файлы" : win.selected.ready ? "Готов к запуску по данным каталога" : "О порте"; width: parent.width; font.pixelSize: 18; font.weight: Font.DemiBold; wrapMode: Text.WordWrap; elide: Text.ElideNone }
                                            Text { text: details.state==="busy" ? "Загрузка данных источника..." : details.data.description || (win.selected.source==="RomsFun" ? "Развёрнутое описание источник не предоставил." : "Описание недоступно."); visible: !services.preview; width: parent.width; color: win.ink; font.pixelSize: 14; wrapMode: Text.WordWrap; textFormat: Text.PlainText }
                                            Repeater {
                                                model: Object.keys(details.data.fields || {})
                                                delegate: RowLayout {
                                                    required property string modelData
                                                    width: parent.width
                                                    Caption { text: modelData; Layout.preferredWidth: 140; elide: Text.ElideRight }
                                                    Text { text: details.data.fields[modelData]; Layout.fillWidth: true; color: win.ink; font.pixelSize:13; wrapMode:Text.WordWrap; textFormat: Text.PlainText }
                                                }
                                            }
                                            Rectangle { visible: !!win.selected.bridge; radius: 7; height: 28; width: 155; color: "#28443e"; Text { anchors.centerIn: parent; text: "Steam / GOG Bridge"; font.pixelSize: 11; color: win.accent } }
                                        }
                                        Column {
                                            objectName: "portRequirementsContent"
                                            width: parent.width; spacing: 10; visible: portPage.activeTab==="requirements"
                                            LabelText { text: "Совместимость и оригинальные данные"; font.pixelSize: 17; font.weight: Font.DemiBold; width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone }
                                            Caption { text: "Устройство / прошивка"; color: win.accent }
                                            Text { text:win.selected.source==="RomsFun"?(romWorkflow.supportsGame(win.selected)?"Профиль есть; окружение проверяется перед установкой":"Профиль установки не добавлен"):(win.selected.compat || "Не указаны"); width: parent.width; color: win.ink; font.pixelSize: 14; wrapMode: Text.WordWrap }
                                            Text { text: win.selected.bridge ? "Для рецепта переноса требуется совместимая версия оригинальной игры. Наличие файлов на ПК пока не проверено." : "Требования версии и дополнительные файлы следует проверять по источнику."; width: parent.width; color: win.muted; font.pixelSize: 13; wrapMode: Text.WordWrap }
                                            Caption { visible: !!details.data.instructions; text: "Инструкция от источника"; color: win.accent }
                                            Text { visible: !!details.data.instructions; text: details.data.instructions || ""; width: parent.width; color: win.ink; font.pixelSize:13; wrapMode:Text.WordWrap; textFormat:Text.PlainText }
                                            Caption { visible: !!win.selected.required; text: "ТРЕБУЕМЫЕ ФАЙЛЫ И КАТАЛОГИ"; color: win.accent }
                                            Text { visible: !!win.selected.required; text: win.selected.required || ""; width: parent.width; color: win.ink; font.family: "monospace"; font.pixelSize: 12; wrapMode: Text.WrapAnywhere }
                                        }
                                        Column {
                                            objectName: "portFilesContent"
                                            width: parent.width; spacing: 10; visible: portPage.activeTab==="files"
                                            LabelText { text: "Файлы пакета"; font.pixelSize: 17; font.weight: Font.DemiBold }
                                            RowLayout { width: parent.width; spacing: 8
                                                Image { source: "icons/hard-drive.svg"; Layout.preferredWidth: 20; Layout.preferredHeight: 20; sourceSize.width: 64; sourceSize.height: 64 }
                                                LabelText { text: win.selected.package || "Имя архива не указано"; Layout.fillWidth: true }
                                                Caption { text: win.selected.size || "—" }
                                            }
                                            Text { text: "Список установленного содержимого появится после подключения консоли. Этот экран пока показывает только метаданные пакета."; width: parent.width; color: win.muted; font.pixelSize: 13; wrapMode: Text.WordWrap }
                                            Caption { visible: !!win.selected.info; text: "СТРАНИЦА ИСТОЧНИКА"; color: win.accent }
                                            Text { visible: !!win.selected.info; text: win.selected.info || ""; width: parent.width; font.pixelSize: 12; color: win.muted; wrapMode: Text.WrapAnywhere }
                                        }
                                    }
                                }
                            }
                            ColumnLayout {
                                id: dashboardRight
                                objectName: "dashboardRight"
                                anchors.right: parent.right; anchors.top: parent.top
                                width: parent.rightWidth
                                height: implicitHeight
                                spacing: 14
                                Panel {
                                    Layout.fillWidth: true; Layout.preferredHeight: dashboardColumns.heroHeight
                                    radius: 14; color: "#202d39"
                                    border.color: "#3d5060"
                                    Column {
                                        anchors.fill: parent; anchors.margins: 17; spacing: 8
                                        LabelText { text: win.selected.source==="OldBits" ? "OldBits Hub" : win.selected.source==="RomsFun" ? "Информация об игре" : "Установка порта"; width: parent.width; font.pixelSize: 21; font.weight: Font.Bold }
                                        Caption { text: win.selected.source==="OldBits" ? "Статус источника" : win.selected.source==="RomsFun" ? "Платформа" : "Пакет"; width: parent.width }
                                        LabelText { objectName: "portPackageSize"; text: win.selected.source==="OldBits" ? win.sourceStatus(win.selected,true) : win.selected.source==="RomsFun" ? win.selected.kind || "—" : win.selected.size || "—"; width:parent.width; font.pixelSize: win.externalProvider(win.selected)?22:26; font.weight: Font.DemiBold; wrapMode: Text.WordWrap; maximumLineCount:2 }
                                        Rectangle { width: parent.width; height: 1; color: "#34444e" }
                                        Column {
                                            width: parent.width; spacing: 5
                                            RowLayout {
                                                width: parent.width; spacing: 7
                                                Image { objectName: "portTransferIcon"; source: win.transferIcon(); Layout.preferredWidth: 17; Layout.preferredHeight: 17; sourceSize.width: 64; sourceSize.height: 64 }
                                                Caption {
                                                    objectName: "portTransferStatus"
                                                    text: win.selectedConsoleInstalled && !win.selectedInstalling ? "Установлено на консоли" : win.selectedInstalling ? "Передача на консоль · "+packages.installPercent+"%" : win.selectedCached ? "Скачано на ПК · проверено" : win.selected.source==="OldBits" ? "Пакеты выдаёт OldBits Hub" : win.selected.source==="RomsFun" ? win.romSourceStatus() : win.selectedJobState==="downloading" ? "Загружается · "+win.selectedJobProgress+"%" : win.selectedJobState==="complete" ? "Пакет проверен и сохранён" : win.selectedJobState==="error" ? "Ошибка загрузки" : win.selectedJobState==="queued" ? "В очереди" : packages.cacheState==="checking" ? "Проверка локальных пакетов..." : !win.selected.downloadable ? "Пакет не предоставлен" : "Загрузка на компьютер"
                                                    color: win.selectedConsoleInstalled || win.selectedJobState==="downloading" || win.selectedJobState==="complete" ? win.accent : (win.selectedJobState==="queued" || win.selected.source==="RomsFun") ? "#d5b989" : win.muted
                                                    Layout.fillWidth: true; font.pixelSize: 12
                                                }
                                            }
                                            TransferTrack { objectName: "portTransferProgress"; visible: win.selectedCached || win.selectedJobIndex>=0; width: parent.width; percent: win.selectedInstalling ? packages.installPercent : win.selectedJobProgress }
                                        }
                                        LinkButton {
                                            id: portQueueButton
                                            objectName: "queueDemoButton"; width: parent.width
                                            text: win.selectedConsoleInstalled && !win.selectedInstalling ? "Установлено на консоли" : win.selectedInstalling ? "Отменить передачу" : win.selectedCached ? "Установить на консоль" : win.selected.source==="OldBits" ? "Перейти в OldBits" : win.selected.source==="RomsFun" ? (romWorkflow.supportsGame(win.selected)?"Добавить свой ROM":details.data.sourceAvailability==="unavailable"?"Образ недоступен":"Нет профиля установки") : win.selectedJobState==="downloading" || win.selectedJobState==="queued" ? "Отменить загрузку" : win.selectedJobState==="error" ? "Повторить загрузку" : win.selectedJobState==="complete" ? "Убрать из списка" : services.preview ? "В очередь" : win.returnPage==="steam" && !!win.selectedBridgeRow.catalogId ? "Скачать ZIP порта" : "Скачать пакет"
                                            enabled: !win.selectedConsoleInstalled && (win.selected.source==="RomsFun" ? romWorkflow.supportsGame(win.selected) && !packages.installing && !romWorkflow.busy : win.externalProvider(win.selected) ? win.validProviderPage(win.selected) : win.selectedInstalling ? true : win.selectedCached ? win.canInstallIds([win.selected.id]) : services.preview || win.selectedJobIndex>=0 || (!!win.selected.downloadable && packages.cacheState!=="checking"))
                                            primary: win.externalProvider(win.selected) ? enabled : win.selectedCached ? enabled : win.selectedJobIndex<0
                                            onClicked: { if(win.selected.source==="RomsFun") { romSetupDialog.multiStage=false; romSetupDialog.autoInstallRequested=services.deviceState==="scanned" && services.deviceTarget.kind==="adb"; romWorkflow.prepare(win.selected,services.deviceTarget); romSetupDialog.open() } else if(win.externalProvider(win.selected)) win.requestProviderPage(win.selected); else if(win.selectedInstalling) packages.cancelInstall(); else if(win.selectedCached) win.requestInstall([win.selected.id]); else if(win.selectedJobState==="error") { win.cancelJob(win.selected.id); win.queueGame(win.selected, portQueueButton) } else if(win.selectedJobIndex>=0) win.cancelJob(win.selected.id); else win.queueGame(win.selected,portQueueButton) }
                                        }
                                        LinkButton { visible: (win.selected.source==="RomsFun" || !win.externalProvider(win.selected)) && !win.selectedCached && !win.selectedConsoleInstalled; width: parent.width; text: win.selected.source==="OldBits" ? "Страница OldBits" : win.selected.source==="RomsFun" ? "Страница источника" : win.selected.bridge ? "Открыть Steam Bridge" : "Подключить устройство"; onClicked: { if(win.selected.source==="RomsFun" || win.selected.source==="OldBits") win.requestProviderPage(win.selected); else win.page=win.selected.bridge?"steam":"device" } }
                                        LinkButton {
                                            id: portDeleteButton
                                            objectName: "portDeleteButton"
                                            visible: win.selectedCached || win.selectedConsoleInstalled
                                            width: parent.width; text: "Удалить"; scale:1
                                            enabled: !packages.cacheBusy && !packages.installing
                                            contentItem: Item {
                                                implicitHeight:20
                                                Row {
                                                    anchors.centerIn:parent; spacing:7
                                                    Text { text:portDeleteButton.text; font:portDeleteButton.font; color:portDeleteButton.enabled ? win.ink : win.muted; anchors.verticalCenter:parent.verticalCenter }
                                                    Image {
                                                        anchors.verticalCenter:parent.verticalCenter
                                                        source:"icons/chevron-right.svg"; width:16; height:16; sourceSize.width:64; sourceSize.height:64
                                                        rotation:portDeleteMenu.visible ? -90 : 90
                                                        Behavior on rotation { NumberAnimation { duration:160; easing.type:Easing.InOutCubic } }
                                                    }
                                                }
                                            }
                                            onClicked: portDeleteMenu.visible ? portDeleteMenu.close() : portDeleteMenu.openAnchored()
                                            Popup {
                                                id: portDeleteMenu
                                                objectName: "portDeleteMenu"
                                                parent:portDeleteButton
                                                x:0; y:portDeleteButton.height+5; width:portDeleteButton.width; height:108
                                                padding:6; modal:false; focus:true
                                                margins:0
                                                closePolicy:Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
                                                background:Panel { color:"#202a36"; radius:10; border.color:"#415363" }
                                                function openAnchored() {
                                                    const p=portDeleteButton.mapToItem(Overlay.overlay,0,portDeleteButton.height+5)
                                                    x=0
                                                    y=p.y+height<=Overlay.overlay.height-4 ? portDeleteButton.height+5 : -height-5
                                                    open()
                                                }
                                                enter:Transition { NumberAnimation { property:"opacity"; from:0; to:1; duration:145; easing.type:Easing.OutCubic } }
                                                exit:Transition { NumberAnimation { property:"opacity"; to:0; duration:100; easing.type:Easing.InCubic } }
                                                contentItem:Column {
                                                    id:deleteMenuItems; spacing:3
                                                    LinkButton {
                                                        objectName:"deletePcMenuItem"; width:parent.width
                                                        text:"Удалить с ПК"; enabled:win.selectedCached
                                                        onClicked:{ portDeleteMenu.close(); win.requestDelete([win.selected.id]) }
                                                        contentItem:Row {
                                                            spacing:8
                                                            Image { source:"icons/trash.svg"; width:16; height:16; sourceSize.width:64; sourceSize.height:64; anchors.verticalCenter:parent.verticalCenter }
                                                            Text { text:"Удалить с ПК"; color:win.selectedCached?win.ink:win.muted; font.pixelSize:13; anchors.verticalCenter:parent.verticalCenter }
                                                        }
                                                    }
                                                    LinkButton {
                                                        id:deleteConsoleMenuItem; objectName:"deleteConsoleMenuItem"; width:parent.width; enabled:win.canRemoveGame(win.selectedInstalledRecord); onClicked:{portDeleteMenu.close();win.requestConsoleDelete(win.selectedInstalledRecord)}
                                                        text:"Удалить с консоли"
                                                        contentItem:Row {
                                                            spacing:8
                                                            Image { source:"icons/gamepad-2.svg"; width:16; height:16; opacity:deleteConsoleMenuItem.enabled?1:0.6; sourceSize.width:64; sourceSize.height:64; anchors.verticalCenter:parent.verticalCenter }
                                                            Text { text:"Удалить с консоли"; color:deleteConsoleMenuItem.enabled?win.ink:win.muted; font.pixelSize:13; anchors.verticalCenter:parent.verticalCenter }
                                                        }
                                                    }
                                                    Caption { text:win.selectedConsoleInstalled?"Проверка перед удалением":"Порт на консоли не найден"; width:parent.width; font.pixelSize:10; leftPadding:8 }
                                                }
                                            }
                                            Connections { target:win; function onPageChanged(){portDeleteMenu.close()} function onSelectedChanged(){portDeleteMenu.close()} function onWidthChanged(){portDeleteMenu.close()} function onHeightChanged(){portDeleteMenu.close()} }
                                            Connections { target:scroll.contentItem; function onContentYChanged(){ if(portDeleteMenu.visible)portDeleteMenu.close() } }
                                        }
                                        Caption { text: win.selectedCached ? (services.deviceState==="scanned" ? "Передача через PortMaster" : "Подключите консоль в «Устройства»") : services.preview ? "Демо: реальная загрузка отключена." : win.selected.source==="OldBits" ? ((win.selected.status==="Coming soon" || win.selected.status==="In development") ? "Установка после выпуска через OldBits Hub" : "Установка через OldBits Hub") : win.selected.source==="RomsFun" ? (romWorkflow.supportsGame(win.selected)?"Автозагрузка в Link недоступна.":"Нет проверенного профиля для "+(win.selected.kind || "этой платформы")+".") : win.selected.downloadable ? "ZIP на ПК · установка отдельно" : "Нет официального пакета для загрузки"; width: parent.width; color: "#e7c182"; font.pixelSize: 11 }
                                    }
                                }
                                Panel {
                                    Layout.fillWidth: true
                                    objectName: "portDetailsRight"
                                    Layout.preferredHeight: dashboardColumns.lowerHeight
                                    radius: 14; color: dashboardColumns.merged ? "transparent" : "#182631"
                                    border.width: dashboardColumns.merged ? 0 : 1
                                    Column {
                                        id: portInfo
                                        anchors.top: parent.top; anchors.left: parent.left; anchors.right: parent.right; anchors.margins: 16
                                        spacing: 13
                                        LabelText { text: "Информация"; font.pixelSize: 19; font.weight: Font.DemiBold }
                                        Repeater {
                                            model: [{key:"Источник",value:win.selected.source || "—"},{key:"Совместимость",value:win.selected.source==="RomsFun"?(romWorkflow.supportsGame(win.selected)?"Есть профиль установки":"Нет проверенного профиля"):(win.selected.compat || "Не указана")},{key:"Тип порта",value:win.selected.kind || "—"},{key:"Статус",value:win.sourceStatus(win.selected,false)}]
                                            delegate: RowLayout {
                                                required property var modelData
                                                width: portInfo.width; spacing: 8
                                                Caption { text: modelData.key; Layout.preferredWidth: 103 }
                                                Text { text: modelData.value; Layout.fillWidth: true; color: win.ink; font.pixelSize: 12; wrapMode: Text.WordWrap }
                                            }
                                        }
                                    }
                                }
                            }
                        }
                        property string activeTab: "overview"
                        Connections { target: win; function onSelectedChanged() { portPage.activeTab="overview"; details.load(win.selected) } }
                    }



                    Column {
                        objectName:"localGamePage"
                        visible:win.page==="local"; width:content.inner; spacing:16
                        RowLayout {
                            width:parent.width; spacing:10
                            LinkButton { objectName:"localBackButton"; implicitWidth:38; implicitHeight:34; text:""; Accessible.name:"Назад"; contentItem:Image { source:"icons/arrow-left.svg"; fillMode:Image.PreserveAspectFit; sourceSize.width:96; sourceSize.height:96 } onClicked:win.backFromPort() }
                            Caption { Layout.fillWidth:true; text:"Моя библиотека / "+(win.localSelected.title || "") }
                        }
                        Text { text:win.localSelected.title || ""; color:win.ink; font.pixelSize:36; font.weight:Font.Bold; width:parent.width; wrapMode:Text.WordWrap; textFormat:Text.PlainText }
                        Row { spacing:8
                            Rectangle { width:localType.implicitWidth+24; height:27; radius:7; color:"#29443f"; Text { id:localType; anchors.centerIn:parent; text:win.localSelected.recordType==="rom"?"ROM":"Локальный порт"; color:win.accent; font.pixelSize:12 } }
                            Rectangle { width:localPlatform.implicitWidth+24; height:27; radius:7; color:"#253b38"; Text { id:localPlatform; anchors.centerIn:parent; text:win.localSelected.platform || "Консоль"; color:win.accent; font.pixelSize:11 } }
                        }
                        RowLayout {
                            width:parent.width; spacing:14
                            Panel {
                                Layout.fillWidth:true; Layout.preferredHeight:280; color:"#192632"
                                Column { anchors.fill:parent; anchors.margins:12; spacing:8
                                    Rectangle { width:parent.width; height:226; color:"#14212a"; radius:9; clip:true; ArtworkFrame { anchors.fill:parent; artwork:win.localSelected.art || ""; gameTitle:win.localSelected.title || ""; detailFit:true } }
                                    Caption { text:win.localSelected.art?"Обложка из библиотеки":"Обложка не найдена"; width:parent.width }
                                }
                            }
                            Panel {
                                Layout.preferredWidth:Math.min(310,parent.width*.38); Layout.preferredHeight:280; color:"#202d39"; border.color:"#3d5060"
                                Column { anchors.fill:parent; anchors.margins:17; spacing:11
                                    LabelText { text:"Файл на консоли"; width:parent.width; font.pixelSize:21; font.weight:Font.Bold }
                                    Caption { text:"Размер" }
                                    LabelText { text:win.localSelected.demoSize || win.localSelected.size || "—"; font.pixelSize:26; font.weight:Font.DemiBold }
                                    Rectangle { width:parent.width; height:1; color:"#34444e" }
                                    Row { spacing:7; Image { source:"icons/check-active.svg"; width:16; height:16; sourceSize.width:64; sourceSize.height:64 } Caption { text:win.libraryStatus(win.localSelected); color:win.accent } }
                                    LinkButton { objectName:"localRemoveButton"; text:"Удалить с консоли"; width:parent.width; enabled:win.canRemoveGame(win.localSelected); onClicked:win.requestConsoleDelete(win.localSelected) }
                                    Caption { text:"Версия и точное соответствие записи в маркетплейсе не подтверждены."; width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone; color:"#d5b989" }
                                }
                            }
                        }
                        Panel {
                            width:parent.width; height:localInfo.implicitHeight+34; color:"#182631"
                            Column { id:localInfo; x:17; y:17; width:parent.width-34; spacing:12
                                LabelText { text:"Информация"; font.pixelSize:20; font.weight:Font.Bold }
                                Caption { text:"Путь к файлу"; color:win.accent }
                                Text { text:win.localSelected.location || "—"; width:parent.width; color:win.ink; wrapMode:Text.WrapAnywhere; textFormat:Text.PlainText; font.pixelSize:13 }
                                Caption { text:"Link обнаружил файл на консоли, но не будет подменять его другой версией из интернета."; width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                            }
                        }
                    }
                    Column {
                        visible: win.page==="device"; width: content.inner; spacing: 16
                        Panel {
                            width: parent.width; height: services.deviceState==="busy" ? 260 : 222
                            Behavior on height { NumberAnimation { duration:160; easing.type:Easing.OutCubic } }
                            RowLayout {
                                anchors.fill: parent; anchors.margins: 22; spacing: 22
                                Item {
                                    objectName:"deviceConsoleIllustration"
                                    Layout.preferredWidth:224; Layout.preferredHeight:143
                                    Canvas {
                                        id:deviceConsole
                                        anchors.fill:parent
                                        onWidthChanged:requestPaint()
                                        onHeightChanged:requestPaint()
                                        onPaint:{
                                            const ctx=getContext("2d");ctx.reset();ctx.clearRect(0,0,width,height)
                                            const sx=width/290, sy=sx*1.10
                                            ctx.save();ctx.translate(0,(height-150*sy)/2);ctx.scale(sx,sy)
                                            const body="#2b3845", screen="#17212b", outline="#445663"
                                            ctx.strokeStyle=outline;ctx.lineWidth=1.6
                                            function rounded(x,y,w,h,r,fill) {
                                                ctx.beginPath();ctx.moveTo(x+r,y);ctx.lineTo(x+w-r,y);ctx.quadraticCurveTo(x+w,y,x+w,y+r);ctx.lineTo(x+w,y+h-r);ctx.quadraticCurveTo(x+w,y+h,x+w-r,y+h);ctx.lineTo(x+r,y+h);ctx.quadraticCurveTo(x,y+h,x,y+h-r);ctx.lineTo(x,y+r);ctx.quadraticCurveTo(x,y,x+r,y);ctx.closePath();ctx.fillStyle=fill;ctx.fill();ctx.stroke()
                                            }
                                            function cross(cx,cy,s) {
                                                const a=s*.24,b=s*.5
                                                ctx.beginPath();ctx.moveTo(cx-a,cy-b);ctx.lineTo(cx+a,cy-b);ctx.lineTo(cx+a,cy-a);ctx.lineTo(cx+b,cy-a);ctx.lineTo(cx+b,cy+a);ctx.lineTo(cx+a,cy+a);ctx.lineTo(cx+a,cy+b);ctx.lineTo(cx-a,cy+b);ctx.lineTo(cx-a,cy+a);ctx.lineTo(cx-b,cy+a);ctx.lineTo(cx-b,cy-a);ctx.lineTo(cx-a,cy-a);ctx.closePath();ctx.fillStyle=screen;ctx.fill();ctx.stroke()
                                            }
                                            function circle(cx,cy,r){ctx.beginPath();ctx.arc(cx,cy,r,0,Math.PI*2);ctx.fillStyle=screen;ctx.fill();ctx.stroke()}
                                            rounded(17,21,254,108,24,body)
                                            rounded(81,35,126,79,8,screen)
                                            cross(50,66,34)
                                            circle(236,52,7);circle(250,66,7);circle(236,80,7);circle(222,66,7)
                                            circle(51,103,10);circle(236,103,10)

                                            ctx.restore()
                                        }
                                    }
                                    Text { anchors.centerIn:parent; anchors.verticalCenterOffset:0; text:"LINK"; color:win.accent; font.weight:Font.Bold; font.letterSpacing:2.6; font.pixelSize:17 }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true; spacing: 10
                                    Caption { text: "ПОДКЛЮЧЕНИЕ УСТРОЙСТВА"; color: win.accent; font.letterSpacing: 1.5 }
                                    LabelText { text: services.deviceState==="busy" ? "Чтение библиотеки..." : services.deviceState==="scanned" ? (services.deviceTarget.firmware==="knulli"?"KNULLI":services.deviceTarget.firmware==="muos"?"muOS":"Консоль обнаружена") : "Нет подключения"; font.pixelSize: 24; font.weight: Font.Bold; Layout.fillWidth: true }
                                    Caption { text: services.deviceState==="scanned" ? services.deviceLabel + " · библиотека прочитана" : services.deviceState==="busy"?"Проверяем соединение и содержимое консоли.":"Подключите консоль по кабелю, Wi-Fi или через карту памяти."; Layout.fillWidth: true; wrapMode: Text.WordWrap; elide: Text.ElideNone }
                                    ColumnLayout {
                                        visible:services.deviceState==="busy"; Layout.fillWidth:true; spacing:6
                                        Caption { text:services.deviceProgress.label || "Подключение устройства"; Layout.fillWidth:true; color:win.accent }
                                        ScanTrack { objectName:"deviceScanTrack"; Layout.fillWidth:true; active:services.deviceState==="busy"; completed:services.deviceProgress.done || 0; total:services.deviceProgress.total || 0 }
                                    }
                                    RowLayout {
                                        LinkButton { objectName:"connectDevice"; text:services.deviceState==="scanned"?"Подключить другое устройство":"Подключить устройство"; primary:true; enabled:services.deviceState!=="busy" && !packages.installing && !romWorkflow.busy; onClicked:connectDialog.open() }
                                        LinkButton { text: "Отключить"; visible: services.deviceState==="scanned"; onClicked: services.disconnectDevice() }
                                    }
                                }
                            }
                        }
                        Panel {
                            width:parent.width; height:hubBody.implicitHeight+40
                            Column {
                                id:hubBody; x:20; y:20; width:parent.width-40; spacing:11
                                LabelText { text:"AnberHub на консоли"; font.pixelSize:19; font.weight:Font.Bold }
                                Caption { width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone; text:services.deviceTarget.hubPresent ? "Обнаружен AnberHub"+(services.deviceTarget.hubVersion?" "+services.deviceTarget.hubVersion:"")+". Обновление будет доступно после проверки состава установки." : win.usbStageSupported?"Установка проверенного локального ARM64-релиза без изменения прошивки.":"Подключите поддерживаемую консоль по USB для установки AnberHub." }
                                Flow {
                                    width:parent.width; spacing:8
                                    LinkButton { objectName:"installAnberHub"; text:services.deviceTarget.hubPresent?"Обновить AnberHub":"Установить AnberHub"; primary:enabled; enabled:win.usbStageSupported && !services.deviceTarget.hubPresent && !packages.installing && !romWorkflow.busy && packages.hubRemovalState!=="checking"; onClicked:hubConfirm.open() }
                                    LinkButton { objectName:"removeAnberHub"; text:"Удалить AnberHub"; visible:!!services.deviceTarget.hubPresent; enabled:win.usbStageSupported && !packages.installing && !romWorkflow.busy && packages.hubRemovalState!=="checking"; onClicked:{hubRemoveDialog.open();packages.checkHubRemoval(services.deviceTarget.serial)} }

                                }
                                Column {
                                    width:parent.width; visible:packages.installing; spacing:7
                                    Caption { text:packages.installMessage; width:parent.width }
                                    TransferTrack { width:parent.width; percent:packages.installPercent }
                                }
                            }
                        }
                    }
                    Column {
                        id: libraryPage
                        objectName: "libraryPage"
                        visible: win.page==="library"; width: content.inner; spacing: 15
                        property string location: "console"
                        property var pcSelectedIds: []
                        property var consoleSelectedIds: []
                        readonly property var selectedIds: location==="pc" ? pcSelectedIds : consoleSelectedIds
                        function setSelectedIds(ids) { if(location==="pc")pcSelectedIds=ids;else consoleSelectedIds=ids }
                        property var games: location==="pc" ? backend.cachedLibrary(packages.cachedIds) : services.preview ? backend.demoLibrary() : services.library.map(g=>Object.assign({},g,packages.updateSerial===services.deviceTarget.serial?(packages.updateChecks[g.id] || {}):{}))
                        function toggleSelection(id) { if(selectedIds.includes(id))setSelectedIds(selectedIds.filter(x=>x!==id));else if(location==="pc" || selectedIds.length<128)setSelectedIds(selectedIds.concat([id])) }
                        function selectVisible() {
                            const ids=filtered.map(g=>g.id)
                            const all=ids.length && ids.every(id=>selectedIds.includes(id))
                            const next=all ? selectedIds.filter(id=>!ids.includes(id)) : Array.from(new Set(selectedIds.concat(ids)))
                            setSelectedIds(location==="console"?next.slice(0,128):next)
                        }
                        function changeLocation(next) { if(next===location)return; location=next; updatesOnly=false; query=""; librarySearch.clear() }
                        property string query: ""
                        property bool updatesOnly: false
                        property string pendingLayout: win.libraryLayout
                        property real viewOpacity: 1
                        function changeView(next) {
                            if(libraryTween.running ? pendingLayout===next : win.libraryLayout===next) return
                            pendingLayout=next
                            libraryTween.restart()
                        }
                        SequentialAnimation {
                            id: libraryTween
                            NumberAnimation { target: libraryPage; property: "viewOpacity"; to: 0.14; duration: 110; easing.type: Easing.InCubic }
                            ScriptAction { script: win.libraryLayout=libraryPage.pendingLayout }
                            NumberAnimation { target: libraryPage; property: "viewOpacity"; to: 1; duration: 220; easing.type: Easing.OutCubic }
                        }
                        readonly property int updates: games.filter(g=>g.updateAvailable).length
                        readonly property var filtered: games.filter(g=>(!updatesOnly || g.updateAvailable) && g.title.toLowerCase().includes(query.trim().toLowerCase()))
                        function mockAction(game,action) { win.demoMessage("Демо: "+action+" «"+game.title+"». Реальная библиотека консоли пока не подключена.") }
                        RowLayout {
                            width:parent.width; spacing:8
                            LinkButton { objectName:"libraryConsoleTab"; text:"На консоли"; selected:libraryPage.location==="console"; onClicked:libraryPage.changeLocation("console") }
                            LinkButton { objectName:"libraryPcTab"; text:"На ПК · "+packages.cachedIds.length; selected:libraryPage.location==="pc"; onClicked:libraryPage.changeLocation("pc") }
                            Item { Layout.fillWidth:true }
                        }
                        Panel {
                            readonly property bool scanning:libraryPage.location==="pc" ? packages.cacheState==="checking" : services.deviceState==="busy"
                            width: parent.width; height: (win.libraryLayout==="classic"?132:94)+(scanning?30:0)
                            Behavior on height { NumberAnimation { duration:160; easing.type:Easing.OutCubic } }
                            color: "#192632"
                            RowLayout {
                                anchors.fill: parent; anchors.margins: 16; spacing: 14
                                Rectangle {
                                    Layout.preferredWidth: 48; Layout.preferredHeight: 48; radius: 11; color: "#293d49"
                                    Image { anchors.centerIn: parent; source: "icons/gamepad-2.svg"; width: 28; height: 28; sourceSize.width: 96; sourceSize.height: 96 }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 5
                                    LabelText { text:libraryPage.location==="pc"?"Локальные пакеты":services.preview?"Демо-библиотека":services.deviceState==="scanned"?"Игры на консоли":services.deviceState==="busy"?"Обновление библиотеки":services.deviceState==="stale"?"Последний снимок библиотеки":"Устройство не подключено"; font.pixelSize:20; font.weight:Font.Bold; Layout.fillWidth:true }
                                    Caption { text:libraryPage.location==="pc"?(packages.cacheState==="checking"?"Проверяем сохранённые пакеты...":"ZIP сохранены на ПК. Перенос на консоль выполняется отдельно."):services.preview?"Данные для демонстрации":services.deviceState==="scanned"?services.deviceLabel+" · "+(packages.updateSerial===services.deviceTarget.serial && Object.keys(packages.updateChecks).length ? "проверено версий: "+Object.keys(packages.updateChecks).length+" из "+services.library.filter(g=>g.recordType==="port").length : "версии не проверены"):services.deviceState==="busy"?"Чтение хранилища; текущий список сохранён.":services.deviceState==="stale"?"Не удалось обновить библиотеку. Можно повторить попытку.":"Подключите консоль или выберите SD-карту."; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone; color:"#d5b989" }
                                    ColumnLayout {
                                        visible:libraryPage.location==="pc" ? packages.cacheState==="checking" : services.deviceState==="busy"; Layout.fillWidth:true; spacing:4
                                        Caption { text:libraryPage.location==="pc" ? "Проверка локальных пакетов…" : (services.deviceProgress.label || "Обновление библиотеки"); Layout.fillWidth:true; color:win.accent }
                                        ScanTrack { objectName:"libraryScanTrack"; Layout.fillWidth:true; active:parent.visible; completed:libraryPage.location==="pc"?(packages.cacheProgress.done || 0):(services.deviceProgress.done || 0); total:libraryPage.location==="pc"?(packages.cacheProgress.total || 0):(services.deviceProgress.total || 0) }
                                    }
                                }
                                LinkButton { text: services.deviceTarget.kind ? "Устройства" : "Подключить консоль"; primary:true; onClicked:win.page="device" }
                            }
                        }
                        RowLayout {
                            width: parent.width; spacing: 9
                            TextField {
                                id: librarySearch
                                objectName: "librarySearch"
                                Layout.fillWidth: true; Layout.preferredHeight: 40
                                placeholderText: "Поиск в библиотеке"; placeholderTextColor: "#78889d"
                                color: win.ink; font.pixelSize: 13; padding: 11
                                background: Rectangle { radius: 9; color: "#1a222e"; border.color: parent.activeFocus ? win.accent : win.border }
                                onTextChanged: libraryPage.query=text
                            }
                            LinkButton { objectName: "libraryUpdatesFilter"; visible: libraryPage.location==="console"; text: "Обновления · "+libraryPage.updates; enabled: services.preview || libraryPage.updates>0; selected: libraryPage.updatesOnly; onClicked: libraryPage.updatesOnly=!libraryPage.updatesOnly }
                            Caption { text: libraryPage.filtered.length+" / "+libraryPage.games.length; color: win.accent }
                            LinkButton {
                                id:libraryRefresh
                                objectName:"libraryRefresh"
                                readonly property bool refreshing:libraryPage.location==="pc"?packages.cacheState==="checking":services.deviceState==="busy"
                                text:""; Accessible.name:"Обновить библиотеку"; hoverEnabled:true
                                Layout.preferredWidth:38; Layout.preferredHeight:34
                                leftPadding:8; rightPadding:8; topPadding:6; bottomPadding:6
                                enabled:!refreshing && !packages.installing && !packages.cacheBusy && !romWorkflow.busy && packages.hubRemovalState!=="checking" && (libraryPage.location==="pc" || !!services.deviceTarget.kind)
                                contentItem:Image {
                                    source:"icons/refresh-cw.svg"; mirror:true; fillMode:Image.PreserveAspectFit; sourceSize.width:80; sourceSize.height:80
                                    RotationAnimation on rotation { running:libraryRefresh.refreshing && libraryRefresh.visible; from:0; to:360; duration:850; loops:Animation.Infinite }
                                }
                                onClicked:{
                                    if(libraryPage.location==="pc")packages.refreshCache()
                                    else if(["wifi","knulli_wifi"].includes(services.deviceTarget.kind))wifiRefreshDialog.open()
                                    else services.refreshDevice()
                                }
                                SmoothTip { visible:libraryRefresh.hovered; text:"Обновить библиотеку" }
                            }
                            Repeater {
                                model: [{key:"table",icon:"library-table",hint:"Таблица"},{key:"artwork",icon:"library-grid",hint:"Сетка обложек"}]
                                delegate: LinkButton {
                                    id: libraryMode
                                    required property var modelData
                                    objectName: "libraryMode_"+modelData.key
                                    text: ""; Accessible.name: modelData.hint
                                    hoverEnabled: true
                                    selected: win.libraryLayout===modelData.key
                                    implicitWidth: 38; implicitHeight: 34
                                    Layout.preferredWidth: 38; Layout.preferredHeight: 34
                                    leftPadding: 8; rightPadding: 8; topPadding: 6; bottomPadding: 6
                                    contentItem: Image { source: "icons/"+libraryMode.modelData.icon+(libraryMode.selected?"-active":"")+".svg"; fillMode: Image.PreserveAspectFit; sourceSize.width: 96; sourceSize.height: 96; smooth: true }
                                    onClicked: libraryPage.changeView(modelData.key)
                                    SmoothTip { visible: libraryMode.hovered; text: libraryMode.modelData.hint }
                                }
                            }
                        }
                        Panel {
                            objectName:"pcBatchActions"
                            visible:libraryPage.location==="pc" || services.deviceState==="scanned" || services.preview
                            width:parent.width; height:64; color:"#182631"
                            RowLayout {
                                anchors.fill:parent; anchors.margins:10; spacing:8
                                LinkButton { objectName:"pcSelectAll"; text:libraryPage.filtered.length && libraryPage.filtered.every(g=>libraryPage.selectedIds.includes(g.id)) ? "Снять выбор" : "Выбрать все"; enabled:libraryPage.filtered.length>0; onClicked:libraryPage.selectVisible() }
                                Caption { text:"Выбрано: "+libraryPage.selectedIds.length; Layout.fillWidth:true; color:win.accent }
                                LinkButton { objectName:"pcBatchInstall"; visible:libraryPage.location==="pc"; text:"Установить на консоль"; primary:enabled; enabled:win.canInstallIds(libraryPage.selectedIds); onClicked:win.requestInstall(libraryPage.selectedIds) }
                                LinkButton { objectName:"consoleBatchUpdate"; visible:libraryPage.location==="console"; text:"Проверить версии"; enabled:win.canCheckUpdates(libraryPage.selectedIds.length ? libraryPage.selectedIds : libraryPage.games.map(g=>g.id)); onClicked:win.checkConsoleUpdates(libraryPage.selectedIds.length ? libraryPage.selectedIds : libraryPage.games.map(g=>g.id)) }
                                LinkButton { objectName:"consoleApplyUpdates"; visible:libraryPage.location==="console" && libraryPage.updates>0; text:"Обновить"; primary:enabled; enabled:win.canApplyUpdates(libraryPage.selectedIds.length ? libraryPage.selectedIds : libraryPage.games.map(g=>g.id)); onClicked:win.requestConsoleUpdates(libraryPage.selectedIds.length ? libraryPage.selectedIds : libraryPage.games.map(g=>g.id)); SmoothTip { visible:parent.hovered && !parent.enabled; text:"Нужен исходный проверенный ZIP самостоятельного порта" } }
                                LinkButton { visible:libraryPage.location==="pc"; text:"Обновить"; enabled:false }
                                LinkButton { objectName:"pcBatchDelete"; text:"Удалить"; enabled:libraryPage.location==="pc"?(libraryPage.selectedIds.length>0 && !packages.cacheBusy && !packages.installing):win.canBatchRemove(libraryPage.selectedIds); onClicked:libraryPage.location==="pc"?win.requestDelete(libraryPage.selectedIds):win.requestBatchConsoleDelete(libraryPage.selectedIds) }
                            }
                        }
                        Panel {
                            visible: packages.installing && packages.deviceJobs.length===0
                            width:parent.width; height:74; color:"#182631"
                            ColumnLayout {
                                anchors.fill:parent; anchors.margins:10; spacing:6
                                RowLayout {
                                    Layout.fillWidth:true
                                    LabelText { text:packages.installMessage; Layout.fillWidth:true }
                                    Caption { text:packages.installPercent+"%" }
                                    LinkButton { text:"Отменить"; onClicked:packages.cancelInstall() }
                                }
                                TransferTrack { Layout.fillWidth:true; percent:packages.installPercent }
                            }
                        }
                        DeviceJobsPanel { objectName:"libraryDeviceJobs"; width:parent.width }
                        Column {
                            objectName: "libraryClassic"
                            visible: win.libraryLayout==="classic"; width: parent.width; spacing: 12
                            LabelText { text: "Установленные игры (демо)"; font.pixelSize: 19; font.weight: Font.Bold; width: parent.width }
                            Repeater {
                                model: libraryPage.filtered
                                delegate: LibraryRow {
                                    required property var modelData
                                    required property int index
                                    width: parent.width; separate: true; game: modelData; suffix: "classic_"+index
                                }
                            }
                        }
                        Column {
                            objectName: "libraryTable"
                            visible: win.libraryLayout==="table"; width: parent.width; spacing: 0; opacity: libraryPage.viewOpacity
                            Panel {
                                width: parent.width; height: tableBody.implicitHeight+20; color: "#182631"
                                Column {
                                    id: tableBody
                                    x:10; y:10; width: parent.width-20; spacing: 0
                                    Item {
                                        height: 31; width: parent.width
                                        RowLayout {
                                            anchors.fill: parent; anchors.leftMargin: 10; anchors.rightMargin: 10; spacing: 12
                                            Item { Layout.preferredWidth:22 } Caption { text: "ИГРА"; Layout.fillWidth: true; font.letterSpacing: 0.8 }
                                            Caption { text: "РАЗМЕР"; Layout.preferredWidth: 75; Layout.minimumWidth: 75; Layout.maximumWidth: 75; font.letterSpacing: 0.6 }
                                            Caption { text: "СОСТОЯНИЕ"; Layout.preferredWidth: 142; Layout.minimumWidth: 142; Layout.maximumWidth: 142; font.letterSpacing: 0.6 }
                                            Item { Layout.preferredWidth: 144; Layout.minimumWidth: 144; Layout.maximumWidth: 144 }
                                        }
                                    }
                                    Rectangle { width: parent.width; height: 1; color: "#30404c" }
                                    Repeater {
                                        model: libraryPage.filtered
                                        delegate: LibraryRow {
                                            required property var modelData
                                            required property int index
                                            width: parent.width; game: modelData; suffix: "table_"+index
                                        }
                                    }
                                }
                            }
                        }
                        Column {
                            objectName: "libraryArtwork"
                            visible: win.libraryLayout==="artwork"; width: parent.width; spacing: 12; opacity: libraryPage.viewOpacity
                            Grid {
                                id: libGrid
                                width: parent.width; columns: width>=850?3:2; columnSpacing: 13; rowSpacing: 13
                                Repeater {
                                    model: libraryPage.filtered
                                    delegate: Panel {
                                        id: libCard
                                        required property var modelData
                                        required property int index
                                        objectName: "libraryCard_"+index
                                        width: (libGrid.width-(libGrid.columns-1)*libGrid.columnSpacing)/libGrid.columns
                                        height: libCardBody.implicitHeight+20
                                        color: "#182631"; radius: 13
                                        Column {
                                            id: libCardBody
                                            x:10; y:10; width: parent.width-20; spacing: 8
                                            Rectangle {
                                                width: parent.width; height: 108; radius: 8; color: libCard.modelData.color; clip: true
                                                ArtworkFrame { anchors.fill: parent; artwork: libCard.modelData.art; gameTitle: libCard.modelData.title; portraitHint: win.portraitSource(libCard.modelData.source) }
                                                MouseArea { anchors.fill:parent; cursorShape:Qt.PointingHandCursor; onClicked:win.openLibraryGame(libCard.modelData) }
                                                Rectangle {
                                                    anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 7; radius: 5
                                                    color: libCard.modelData.updateAvailable?"#493c2d":"#203f38"; height: 24; width: cardStatus.implicitWidth+14
                                                    Text { id: cardStatus; anchors.centerIn: parent; text:win.libraryStatus(libCard.modelData); font.pixelSize: 11; color: libCard.modelData.updateAvailable?"#e7c182":win.accent }
                                                }
                                            }
                                            LabelText { text: libCard.modelData.title; font.weight: Font.DemiBold; font.pixelSize: 15; width: parent.width; MouseArea { objectName:"libraryOpen_artwork_"+libCard.index; anchors.fill:parent; cursorShape:Qt.PointingHandCursor; onClicked:win.openLibraryGame(libCard.modelData) } }
                                            RowLayout { width: parent.width; Caption { text:libCard.modelData.recordType==="rom" ? libCard.modelData.platform : libCard.modelData.source; Layout.fillWidth:true } Caption { text: libCard.modelData.demoSize } }
                                            Rectangle { width: parent.width; height: 1; color: "#2c3d48" }
                                            RowLayout { width: parent.width; PCSelection { gameId:libCard.modelData.id } Item { Layout.fillWidth: true } LibraryActions { game: libCard.modelData; suffix: "artwork_"+libCard.index } }
                                        }
                                    }
                                }
                            }
                        }
                        Caption { visible: libraryPage.filtered.length===0; text: libraryPage.location==="pc" ? (packages.cacheState==="checking" ? "Проверяем локальные файлы..." : "Сохранённых пакетов пока нет. Скачайте порт в маркетплейсе.") : !services.preview && services.deviceState!=="scanned" ? "Список появится после чтения консоли или SD-карты." : "Подходящих портов не найдено."; width: parent.width }
                    }
                    Column {
                        id: downloadsPage
                        objectName: "downloadsPage"
                        visible: win.page==="downloads"; width: content.inner; spacing: 14
                        property bool tableMode: win.downloadsLayout==="table"
                        property bool artworkMode: win.downloadsLayout==="artwork"
                        property int sizeWidth: 86
                        property int sourceWidth: 110
                        property int statusWidth: 170
                        property int actionWidth: 36
                        DeviceJobsPanel { objectName:"downloadsDeviceJobs"; width:parent.width }
                        Panel {
                            width: parent.width; height: queueBody.implicitHeight+32
                            radius: 14; color: "#182631"
                            Column {
                                id: queueBody
                                x: 16; y: 16; width: parent.width-32; spacing: 10
                                RowLayout {
                                    width: parent.width; spacing: 12
                                    ColumnLayout {
                                        Layout.fillWidth: true; spacing: 5
                                        LabelText { text: queue.count===0 ? "Нет задач" : win.activeTransferCount>0 ? "Передача файлов" : services.preview ? "Ожидают подключения" : "Состояние загрузок"; font.pixelSize: 20; font.weight: Font.Bold; Layout.fillWidth: true }
                                        Caption { text: services.preview ? "Демо-режим" : "ZIP на ПК · установка отдельно"; Layout.fillWidth: true; wrapMode: Text.WordWrap; elide: Text.ElideNone }
                                    }
                                    LabelText { text: win.activeTransferCount>0 ? win.activeTransferCount+" активно · "+(win.queuedCount-win.activeTransferCount)+" в очереди" : win.queuedCount+" в очереди"; color: win.accent; font.pixelSize: 15; font.weight: Font.DemiBold }
                                    LinkButton { visible: downloadsPage.tableMode; text: "В маркетплейс"; onClicked: win.page="market" }
                                }
                                Rectangle { width: parent.width; height: 1; color: "#30404c" }
                                RowLayout {
                                    visible: downloadsPage.tableMode && queue.count>0
                                    width: parent.width-20; x: 10; spacing: 12
                                    Caption { text: "ПОРТ"; Layout.fillWidth: true; Layout.minimumWidth: 0; font.letterSpacing: 0.6 }
                                    Caption { text: "ИСТОЧНИК"; Layout.preferredWidth: downloadsPage.sourceWidth; Layout.minimumWidth: downloadsPage.sourceWidth; Layout.maximumWidth: downloadsPage.sourceWidth; font.letterSpacing: 0.6 }
                                    Caption { text: "РАЗМЕР"; Layout.preferredWidth: downloadsPage.sizeWidth; Layout.minimumWidth: downloadsPage.sizeWidth; Layout.maximumWidth: downloadsPage.sizeWidth; font.letterSpacing: 0.6 }
                                    Caption { text: "СТАТУС"; Layout.preferredWidth: downloadsPage.statusWidth; Layout.minimumWidth: downloadsPage.statusWidth; Layout.maximumWidth: downloadsPage.statusWidth; font.letterSpacing: 0.6 }
                                    Item { Layout.preferredWidth: downloadsPage.actionWidth; Layout.minimumWidth: downloadsPage.actionWidth; Layout.maximumWidth: downloadsPage.actionWidth }
                                }
                                Column {
                                    width: parent.width; spacing: 0
                                    Repeater {
                                        model: queue
                                        delegate: Rectangle {
                                            id: job
                                            objectName: "queueRow_" + index
                                            required property int index
                                            required property string gameTitle
                                            required property string gameSource
                                            required property string gameSize
                                            required property string gameArt
                                            required property string gameId
                                            required property string gameState
                                            required property int gameProgress
                                            width: parent.width
                                            height: downloadsPage.tableMode ? 52 : downloadsPage.artworkMode ? 76 : 64
                                            color: "#182631"
                                            radius: 7
                                            HoverHandler { id: queueHover; acceptedDevices: PointerDevice.Mouse; blocking: false }
                                            Rectangle {
                                                objectName: "queueHoverHighlight_"+job.index
                                                anchors.fill: parent; radius: parent.radius; color: "#20323c"
                                                opacity: queueHover.hovered ? 1 : 0
                                                Behavior on opacity { NumberAnimation { duration: 180; easing.type: Easing.InOutQuad } }
                                            }
                                            RowLayout {
                                                anchors.fill: parent; anchors.topMargin: 5; anchors.bottomMargin: 5; anchors.leftMargin: 10; anchors.rightMargin: 10; spacing: 12
                                                Rectangle {
                                                    visible: downloadsPage.artworkMode
                                                    Layout.preferredWidth: 108; Layout.minimumWidth: 108; Layout.maximumWidth: 108
                                                    Layout.preferredHeight: 60
                                                    radius: 7; clip: true; color: "#293d49"
                                                    Text { anchors.centerIn: parent; text: job.gameTitle.slice(0,2).toUpperCase(); color: win.muted; font.pixelSize: 20; visible: !queueArt.loaded }
                                                    ArtworkFrame { id: queueArt; anchors.fill: parent; artwork: job.gameArt; gameTitle: job.gameTitle; portraitHint: win.portraitSource(job.gameSource) }
                                                }
                                                ColumnLayout {
                                                    Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 5
                                                    LabelText { text: job.gameTitle; font.pixelSize: 15; font.weight: Font.DemiBold; Layout.fillWidth: true }
                                                    Caption { visible: !downloadsPage.tableMode; text: job.gameSource; Layout.fillWidth: true }
                                                }
                                                Caption {
                                                    visible: downloadsPage.tableMode; text: job.gameSource
                                                    Layout.preferredWidth: downloadsPage.sourceWidth; Layout.minimumWidth: downloadsPage.sourceWidth; Layout.maximumWidth: downloadsPage.sourceWidth
                                                }
                                                LabelText {
                                                    objectName: "queueSize_" + job.index
                                                    text: job.gameSize; font.pixelSize: 13
                                                    Layout.preferredWidth: downloadsPage.sizeWidth; Layout.minimumWidth: downloadsPage.sizeWidth; Layout.maximumWidth: downloadsPage.sizeWidth
                                                }
                                                Column {
                                                    Layout.preferredWidth: downloadsPage.statusWidth; Layout.minimumWidth: downloadsPage.statusWidth; Layout.maximumWidth: downloadsPage.statusWidth
                                                    Layout.alignment: Qt.AlignVCenter
                                                    spacing: 7
                                                    RowLayout {
                                                        width: parent.width; spacing: 5
                                                        Rectangle { Layout.preferredWidth: 7; Layout.preferredHeight: 7; radius: 4; color: job.gameState==="downloading" || job.gameState==="complete" ? win.accent : "#d7ae73" }
                                                        Caption { objectName: "queueState_"+job.index; text: job.gameState==="downloading" ? "Загружается" : job.gameState==="complete" ? "Скачано" : job.gameState==="error" ? "Ошибка" : "В очереди"; color: job.gameState==="downloading" || job.gameState==="complete" ? win.accent : "#d5b989"; Layout.fillWidth: true; font.pixelSize: 12 }
                                                        Caption { visible: job.gameState==="downloading"; text: job.gameProgress+"%"; color: win.accent }
                                                    }
                                                    TransferTrack { objectName: "queueProgress_"+job.index; width: parent.width; percent: job.gameProgress }
                                                }
                                                LinkButton {
                                                    id: removeJob
                                                    objectName: "queueRemove_" + job.index
                                                    text: ""; Accessible.name: job.gameState==="downloading" ? "Отменить загрузку" : "Удалить из очереди"
                                                    hoverEnabled: true
                                                    Layout.preferredWidth: downloadsPage.actionWidth; Layout.minimumWidth: downloadsPage.actionWidth; Layout.maximumWidth: downloadsPage.actionWidth
                                                    Layout.preferredHeight: 32
                                                    topPadding: 8; bottomPadding: 8; leftPadding: 9; rightPadding: 9
                                                    contentItem: Image { source: packages.cachedIds.includes(job.gameId) ? "icons/trash.svg" : "icons/queue-remove.svg"; fillMode: Image.PreserveAspectFit; sourceSize.width: 64; sourceSize.height: 64; smooth: true }
                                                    onClicked: packages.cachedIds.includes(job.gameId) ? win.requestDelete([job.gameId]) : win.cancelJob(job.gameId)
                                                    SmoothTip { visible: removeJob.hovered; text: packages.cachedIds.includes(job.gameId) ? "Удалить ZIP с ПК" : job.gameState==="downloading" ? "Отменить загрузку" : "Убрать из очереди" }
                                                }
                                            }
                                            Rectangle { visible: job.index<queue.count-1; width: parent.width-20; x: 10; height: 1; color: "#2c3d48"; anchors.bottom: parent.bottom }
                                        }
                                    }
                                }
                                Item {
                                    visible: queue.count===0
                                    width: parent.width; height: 112
                                    Column {
                                        anchors.centerIn: parent; spacing: 8
                                        Image { source: "icons/download.svg"; width: 28; height: 28; sourceSize.width: 84; sourceSize.height: 84; anchors.horizontalCenter: parent.horizontalCenter }
                                        LabelText { text: "Очередь пуста"; font.pixelSize: 17; font.weight: Font.DemiBold; anchors.horizontalCenter: parent.horizontalCenter }
                                        Caption { text: "Добавьте порт из маркетплейса"; anchors.horizontalCenter: parent.horizontalCenter }
                                    }
                                }
                            }
                        }
                        Caption { visible: !services.preview; text: "Папка загрузок: "+packages.downloadFolder; width: parent.width; wrapMode: Text.WrapAnywhere; elide: Text.ElideNone }
                        LinkButton { visible: !downloadsPage.tableMode; text: "В маркетплейс"; primary: true; onClicked: win.page="market" }
                    }
                    Column {
                        id:bridgePage
                        objectName:"bridgePage"
                        visible:win.page==="steam"; width:content.inner; spacing:14
                        property var matches:services.bridgeMatches.items || []
                        function coverOptions(game) {
                            const installed=services.library.find(g=>g.catalogId===(game.catalogId || game.id))
                            return [installed && installed.art, game.bridgeArt, game.art, (backend.entryById(game.catalogId || game.id) || {}).art].filter((a,i,list)=>!!a && list.indexOf(a)===i)
                        }
                        function libraryStatus() {
                            switch(services.bridgeMatches.ownedState) {
                                case "visible": return "В открытом списке Steam: "+(services.bridgeMatches.publicCount || 0)+" игр. Это не подтверждение покупки."
                                case "login_required": return "Steam требует вход даже для публичного списка. Можно использовать Web API."
                                case "private": return "Игровые данные профиля закрыты."
                                case "unavailable": return "Список Steam недоступен. Проверьте публичность игровых данных."
                                case "invalid": return "Некорректный профиль Steam или данные Web API."
                                default: return "Публичный список игр Steam можно проверить с вашего согласия."
                            }
                        }
                        function stateLabel(game) {
                            switch(game.matchState) {
                                case "verified": return "Файлы проверены"
                                case "layout_mismatch": return "Несовместимая сборка"
                                case "not_installed": return "Не установлена"
                                default: return "Требуется проверка"
                            }
                        }
                        function reasonLabel(game) {
                            if(String(game.matchReason || "").includes("Windows/XNA"))return "Steam Windows/XNA не соответствует требованиям этого порта."
                            if(String(game.matchReason || "").includes("OpenGL/FNA"))return "OpenGL/FNA найдена, но Steamworks на ARM не проверен. Для этого порта нужна совместимая DRM-free версия."
                            if(game.matchState==="layout_mismatch")return "Проверка структуры файлов не пройдена."
                            if(game.matchState==="candidate")return "Совпадение названия; рецепт переноса пока не проверен."
                            if(game.matchState==="verified")return "Есть проверенный рецепт для локальных файлов."
                            if(game.matchState==="not_installed")return "Сначала установка через официальный клиент Steam."
                            return game.matchReason || ""
                        }
                        function openCatalog(game) {
                            const entry=backend.entryById(game.catalogId || game.id)
                            if(entry.id)win.openGame(entry,game)
                        }
                        function installThroughSteam(game) {
                            const appid=String(game.appId || "")
                            if(!/^[1-9][0-9]{0,9}$/.test(appid) || game.installUri!=="steam://install/"+appid || game.matchState!=="not_installed")return
                            Qt.openUrlExternally(game.installUri)
                        }
                        Panel {
                            width:parent.width; height:bridgeSources.implicitHeight+32; color:"#192632"
                            Column {
                                id:bridgeSources; x:16; y:16; width:parent.width-32; spacing:12
                                RowLayout {
                                    width:parent.width; spacing:12
                                    ColumnLayout {
                                        Layout.fillWidth:true; spacing:5
                                        LabelText { text:"Локальные источники"; font.pixelSize:21; font.weight:Font.Bold; Layout.fillWidth:true }
                                        Caption { text:"Поиск установленных игр и совместимых портов"; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                                    }
                                    LinkButton { objectName:"bridgeScanLibrary"; text:services.bridgeState==="busy"?"Поиск...":"Найти игры"; primary:true; enabled:services.bridgeState!=="busy"; onClicked:services.scanBridge() }
                                }
                                RowLayout {
                                    width:parent.width; spacing:12
                                    Repeater {
                                        model:["Steam","GOG"]
                                        delegate:Rectangle {
                                            required property string modelData
                                            Layout.fillWidth:true; Layout.preferredHeight:55; radius:9; color:"#202d39"; border.color:"#34444e"
                                            RowLayout {
                                                anchors.fill:parent; anchors.margins:12; spacing:9
                                                Image { source:"icons/hard-drive.svg"; Layout.preferredWidth:22; Layout.preferredHeight:22; sourceSize.width:64; sourceSize.height:64 }
                                                LabelText { text:modelData; font.weight:Font.DemiBold; Layout.fillWidth:true }
                                                Caption { text:services.bridgeState==="busy"?"Поиск…":services.bridgeState==="complete"?((services.bridgeMatches.installedCounts || {})[modelData] || 0)+" установлено · "+((services.bridgeMatches.compatibleCounts || {})[modelData] || 0)+" совп.":services.bridgeState==="error"?"Ошибка":"Не проверено"; color:services.bridgeState==="complete"?win.accent:win.muted }
                                            }
                                        }
                                    }
                                }
                                RowLayout {
                                    width:parent.width; spacing:9
                                    Caption {
                                        text:bridgePage.libraryStatus()
                                        Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone; color:services.bridgeMatches.ownedState==="visible"?win.accent:win.muted
                                    }
                                    LinkButton { objectName:"bridgeOwned"; text:services.bridgeMatches.ownedState==="visible"?"Обновить библиотеку Steam":"Импорт библиотеки Steam"; enabled:services.bridgeState!=="busy"; onClicked:steamOwnedDialog.open() }
                                    LinkButton { visible:!!services.bridgeMatches.ownedState && services.bridgeMatches.ownedState!=="not_requested"; text:"Отключить"; enabled:services.bridgeState!=="busy"; onClicked:services.clearBridgeAccount() }
                                }
                            }
                        }
                        RowLayout {
                            width:parent.width; spacing:10
                            LabelText { text:"Найденные игры"; font.pixelSize:20; font.weight:Font.Bold; Layout.fillWidth:true }
                            Caption { text:bridgePage.matches.length+" "+(bridgePage.matches.length%100>=11 && bridgePage.matches.length%100<=14?"совпадений":bridgePage.matches.length%10===1?"совпадение":bridgePage.matches.length%10>=2 && bridgePage.matches.length%10<=4?"совпадения":"совпадений"); color:win.accent }
                        }
                        Panel {
                            width:parent.width; height:Math.max(112,compatibleList.implicitHeight+20); color:"#182631"
                            Column {
                                id:compatibleList; x:10; y:10; width:parent.width-20; spacing:0
                                Repeater {
                                    model:bridgePage.matches
                                    delegate:Rectangle {
                                        id:compatibleRow
                                        objectName:"bridgeGameRow_"+index
                                        required property var modelData
                                        required property int index
                                        width:parent.width; height:Math.max(76,bridgeRowLayout.implicitHeight+18); radius:8; color:"#182631"
                                        HoverHandler { id:bridgeRowHover; acceptedDevices:PointerDevice.Mouse; blocking:false; cursorShape:Qt.PointingHandCursor }
                                        MouseArea { anchors.fill:parent; cursorShape:Qt.PointingHandCursor; onClicked:bridgePage.openCatalog(compatibleRow.modelData) }
                                        Rectangle { anchors.fill:parent; radius:parent.radius; color:"#20323c"; opacity:bridgeRowHover.hovered?1:0; Behavior on opacity { NumberAnimation { duration:180 } } }
                                        RowLayout {
                                            id:bridgeRowLayout; anchors.fill:parent; anchors.margins:9; spacing:12
                                            Rectangle {
                                                Layout.preferredWidth:92; Layout.preferredHeight:58; radius:6; color:compatibleRow.modelData.color || "#263c43"; clip:true
                                                ArtworkFrame {
                                                        id:bridgeRowArt; objectName:"bridgeArt_"+compatibleRow.index; anchors.fill:parent
                                                        property var choices:bridgePage.coverOptions(compatibleRow.modelData)
                                                        property int choiceIndex:0
                                                        onChoicesChanged:choiceIndex=0
                                                        artwork:choices[choiceIndex] || ""
                                                        onFailedChanged:if(failed && choiceIndex+1<choices.length)choiceIndex++
                                                        gameTitle:compatibleRow.modelData.title || compatibleRow.modelData.originalTitle
                                                        portraitHint:win.portraitSource(compatibleRow.modelData.source)
                                                    }
                                            }
                                            ColumnLayout {
                                                Layout.fillWidth:true; Layout.minimumWidth:0; spacing:4
                                                LabelText { text:compatibleRow.modelData.title || compatibleRow.modelData.originalTitle; font.weight:Font.DemiBold; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                                                Caption { text:(compatibleRow.modelData.store || "")+" · "+(compatibleRow.modelData.originalTitle || "Оригинал"); Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                                                Caption { visible:!!compatibleRow.modelData.matchReason; text:bridgePage.reasonLabel(compatibleRow.modelData); Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                                            }
                                            ColumnLayout {
                                                Layout.preferredWidth:132; Layout.minimumWidth:108; spacing:5
                                                Caption { text:bridgePage.stateLabel(compatibleRow.modelData); color:compatibleRow.modelData.matchState==="verified"?win.accent:"#d5b989"; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                                                Caption { visible:compatibleRow.modelData.ownership==="visible"; text:"В списке Steam"; Layout.fillWidth:true }
                                            }
                                            LinkButton {
                                                objectName:"bridgeDetailLibrary_"+compatibleRow.index
                                                text:compatibleRow.modelData.matchState==="not_installed" && !!compatibleRow.modelData.installUri?"Установить через Steam":"Подробнее"
                                                onClicked:compatibleRow.modelData.matchState==="not_installed" && !!compatibleRow.modelData.installUri ? bridgePage.installThroughSteam(compatibleRow.modelData) : bridgePage.openCatalog(compatibleRow.modelData)
                                            }
                                        }
                                        Rectangle { visible:compatibleRow.index<bridgePage.matches.length-1; x:9; width:parent.width-18; height:1; color:"#2c3d48"; anchors.bottom:parent.bottom }
                                    }
                                }
                                Item {
                                    visible:bridgePage.matches.length===0
                                    width:parent.width; height:92
                                    Column {
                                        anchors.centerIn:parent; spacing:7; width:Math.min(parent.width-24,450)
                                        LabelText { text:services.bridgeState==="busy"?"Проверяем игры...":services.bridgeState==="complete"?"Совпадений пока нет":"Нет результатов"; width:parent.width; horizontalAlignment:Text.AlignHCenter; font.pixelSize:17; font.weight:Font.DemiBold }
                                        Caption { text:services.bridgeState==="complete"?"Установленные игры не совпали с каталогом.":"Запустите поиск установленных Steam и GOG игр."; width:parent.width; horizontalAlignment:Text.AlignHCenter; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                                    }
                                }
                            }
                        }
                    }
                    Column {
                        visible: win.page==="settings"; width: content.inner; spacing: 12
                        Panel { width: parent.width; height: 155
                            Column { anchors.fill: parent; anchors.margins: 20; spacing: 12
                                LabelText { text: "О приложении"; font.pixelSize: 21; font.weight: Font.Bold }
                                Caption { text: "AnberHub Link — независимый UI-прототип. Windows / Linux / macOS."; width: parent.width }
                                Caption { text: "Qt Quick + PySide6 Essentials. Лицензии должны быть оформлены до публикации." ; width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone }
                                Caption { text: "Каталог: локальная копия. Настоящие операции отключены."; width: parent.width; color: win.accent }
                            }
                        }
                    }
                }
            }
        }
    }

    FolderDialog {
        id: sdDialog
        title: "Выберите SD-карту или папку Ports"
        onAccepted: services.scanSD(selectedFolder)
    }
    LinkDialog {
        id:steamOwnedDialog
        objectName:"steamOwnedDialog"
        width:Math.min(540,win.width-40)
        property bool consent:false
        property bool apiMode:false
        onOpened:{consent=false; apiMode=false; steamId.text=services.localSteamId()}
        onClosed:{steamApiKey.clear();steamId.clear();consent=false}
        contentItem:ColumnLayout {
            spacing:13
            LabelText { text:"Библиотека Steam"; font.pixelSize:21; font.weight:Font.Bold; Layout.fillWidth:true }
            Caption { text:"В Steam откройте «Редактировать профиль → Приватность». Профиль и игровые данные должны быть общедоступны. Link прочитает только список игр, доступный Steam Community, без входа и пароля."; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            Caption { text:steamOwnedDialog.apiMode?"SteamID (17 цифр)":"SteamID или ссылка на публичный профиль" }
            LinkField { id:steamId; objectName:"steamId"; placeholderText:steamOwnedDialog.apiMode?"7656119...":"https://steamcommunity.com/id/…"; Layout.fillWidth:true }
            Caption { text:"Это видимый список, а не доказательство покупки. Steam может потребовать вход даже для открытого профиля."; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            LinkButton { objectName:"steamApiMode"; text:steamOwnedDialog.apiMode?"Вернуться к публичному профилю":"Дополнительный способ · Steam Web API"; Layout.fillWidth:true
                onClicked:{steamOwnedDialog.apiMode=!steamOwnedDialog.apiMode; steamOwnedDialog.consent=false; steamApiKey.clear()} }
            Caption { visible:steamOwnedDialog.apiMode; text:"Ваш собственный ключ Steam Web API"; Layout.fillWidth:true }
            LinkField { id:steamApiKey; objectName:"steamApiKey"; visible:steamOwnedDialog.apiMode; placeholderText:"Ключ API"; echoMode:TextInput.Password; Layout.fillWidth:true; validator:RegularExpressionValidator { regularExpression:/^[A-Fa-f0-9]{32}$/ } }
            Caption { visible:steamOwnedDialog.apiMode; text:"Ключ не сохраняется. Link использует его только для одного запроса к официальному Steam API."; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            RowLayout {
                Layout.fillWidth:true; spacing:9
                LinkButton { objectName:"steamConsent"; implicitWidth:34; text:steamOwnedDialog.consent?"✓":""; selected:steamOwnedDialog.consent; onClicked:steamOwnedDialog.consent=!steamOwnedDialog.consent }
                Text { text:steamOwnedDialog.apiMode?"Разрешаю запросить список игр через Steam Web API":"Разрешаю прочитать открытый список игр указанного профиля"; Layout.fillWidth:true; color:win.ink; wrapMode:Text.WordWrap; font.pixelSize:13 }
            }
            Rectangle { Layout.fillWidth:true; Layout.preferredHeight:1; color:win.border }
            RowLayout {
                Layout.fillWidth:true; Item { Layout.fillWidth:true }
                LinkButton { text:"Отмена"; onClicked:steamOwnedDialog.close() }
                LinkButton { objectName:"steamImportConfirm"; text:"Импортировать"; primary:true
                    enabled:steamOwnedDialog.consent && (steamOwnedDialog.apiMode?(/^[0-9]{17}$/.test(steamId.text.trim()) && steamApiKey.acceptableInput):services.validPublicSteamProfile(steamId.text))
                    onClicked:{if(steamOwnedDialog.apiMode)services.scanOwnedBridge(steamId.text,steamApiKey.text,true);else services.scanPublicBridge(steamId.text,true);steamOwnedDialog.close()} }
            }
        }
    }
    LinkDialog {
        id:wifiRefreshDialog
        objectName:"wifiRefreshDialog"
        width:Math.min(430,win.width-40)
        onClosed:wifiRefreshPassword.clear()
        contentItem:ColumnLayout {
            spacing:13
            LabelText { text:"Обновить библиотеку по Wi-Fi"; font.pixelSize:20; font.weight:Font.Bold; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            Caption { text:services.deviceLabel; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            LinkField { id:wifiRefreshPassword; objectName:"wifiRefreshPassword"; placeholderText:"Пароль SFTP"; echoMode:TextInput.Password; Layout.fillWidth:true }
            Caption { text:"Пароль не сохраняется после предыдущего подключения."; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            RowLayout {
                Layout.fillWidth:true; Item { Layout.fillWidth:true }
                LinkButton { text:"Отмена"; onClicked:wifiRefreshDialog.close() }
                LinkButton { objectName:"confirmWifiRefresh"; text:"Обновить"; primary:true; enabled:wifiRefreshPassword.text.length>0; onClicked:{services.refreshNetwork(wifiRefreshPassword.text);wifiRefreshDialog.close()} }
            }
        }
    }
    LinkDialog {
        id:connectDialog
        objectName:"connectDialog"
        width:Math.min(520,win.width-40)
        property string method:"usb"
        property string firmware:"knulli"
        property string storage:"Primary Storage"
        onOpened:{if(services.deviceTarget.networkHost && !wifiHost.text.trim())wifiHost.text=services.deviceTarget.networkHost;if(services.deviceTarget.firmware==="knulli" && firmware!=="knulli"){firmware="knulli";wifiPort.text="22"}}
        onClosed:wifiPassword.clear()
        contentItem:ColumnLayout {
            spacing:13
            RowLayout {
                Layout.fillWidth:true; spacing:12
                Rectangle {
                    Layout.preferredWidth:44; Layout.preferredHeight:44; radius:10; color:"#29443f"
                    Image { anchors.centerIn:parent; source:"icons/gamepad-2-active.svg"; width:25; height:25; sourceSize.width:100; sourceSize.height:100 }
                }
                ColumnLayout {
                    Layout.fillWidth:true; spacing:4
                    LabelText { text:"Подключение устройства"; font.pixelSize:21; font.weight:Font.Bold; Layout.fillWidth:true }
                    Caption { text:"Выберите способ подключения консоли"; Layout.fillWidth:true }
                }
            }
            RowLayout {
                Layout.fillWidth:true; spacing:6
                Repeater {
                    model:[{key:"usb",title:"USB-кабель"},{key:"wifi",title:"Wi-Fi"},{key:"sd",title:"SD-карта"}]
                    LinkButton {
                        required property var modelData
                        objectName:"connectMethod_"+modelData.key
                        Layout.fillWidth:true; text:modelData.title
                        selected:connectDialog.method===modelData.key
                        onClicked:connectDialog.method=modelData.key
                    }
                }
            }
            Rectangle { Layout.fillWidth:true; Layout.preferredHeight:1; color:win.border }
            ColumnLayout {
                visible:connectDialog.method==="usb"; Layout.fillWidth:true; spacing:10
                LabelText { text:"Подключение по кабелю"; font.pixelSize:17; font.weight:Font.DemiBold; Layout.fillWidth:true }
                Caption { text:"Включите режим ADB в настройках консоли и подключите USB-кабель с передачей данных. Link сам определит устройство."; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                Caption { text:"USB: доступно чтение библиотеки и проверка окружения."; color:"#d5b989"; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            }
            ColumnLayout {
                visible:connectDialog.method==="wifi"; Layout.fillWidth:true; spacing:10
                Caption { text:"Прошивка"; Layout.fillWidth:true }
                RowLayout {
                    Layout.fillWidth:true; spacing:6
                    LinkButton { text:"KNULLI"; Layout.fillWidth:true; selected:connectDialog.firmware==="knulli"; onClicked:{connectDialog.firmware="knulli";wifiPort.text="22";wifiPassword.clear()} }
                    LinkButton { text:"muOS"; Layout.fillWidth:true; selected:connectDialog.firmware==="muos"; onClicked:{connectDialog.firmware="muos";wifiPort.text="2022";wifiPassword.clear()} }
                }
                RowLayout {
                    Layout.fillWidth:true; spacing:9
                    ColumnLayout {
                        Layout.fillWidth:true; Layout.minimumWidth:0; spacing:5
                        Caption { text:"Адрес консоли" }
                        LinkField { id:wifiHost; objectName:"wifiHost"; placeholderText:"192.168.1.100"; Layout.fillWidth:true }
                    }
                    ColumnLayout {
                        Layout.preferredWidth:92; Layout.minimumWidth:90; Layout.maximumWidth:100; spacing:5
                        Caption { text:"Порт" }
                        LinkField { id:wifiPort; objectName:"wifiPort"; text:"22"; Layout.fillWidth:true; inputMethodHints:Qt.ImhDigitsOnly; validator:IntValidator { bottom:1; top:65535 } }
                    }
                }
                Caption { text:connectDialog.firmware==="knulli"?"Пользователь: root":"Пользователь: muos" }
                LinkField { id:wifiPassword; objectName:"wifiPassword"; placeholderText:"Пароль SFTP"; echoMode:TextInput.Password; Layout.fillWidth:true }
                ColumnLayout {
                    visible:connectDialog.firmware==="muos"; Layout.fillWidth:true; spacing:5
                    Caption { text:"Хранилище" }
                    RowLayout {
                        Layout.fillWidth:true; spacing:5
                        Repeater {
                            model:[{key:"Primary Storage",title:"SD1"},{key:"Secondary Storage",title:"SD2"},{key:"External Storage",title:"USB"}]
                            LinkButton { required property var modelData; text:modelData.title; Layout.fillWidth:true; selected:connectDialog.storage===modelData.key; onClicked:connectDialog.storage=modelData.key }
                        }
                    }
                }
                Caption { text:"Подключите ПК и консоль к одной сети. При первом подключении подтвердите ключ устройства."; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            }
            ColumnLayout {
                visible:connectDialog.method==="sd"; Layout.fillWidth:true; spacing:10
                LabelText { text:"Карта памяти"; font.pixelSize:17; font.weight:Font.DemiBold; Layout.fillWidth:true }
                Caption { text:"Выключите консоль, извлеките карту и подключите её к компьютеру через картридер. Выберите диск с папкой ROMS или Ports."; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            }
            Rectangle { Layout.fillWidth:true; Layout.preferredHeight:1; color:win.border }
            RowLayout {
                Layout.fillWidth:true; spacing:8
                Item { Layout.fillWidth:true }
                LinkButton { text:"Отмена"; onClicked:connectDialog.close() }
                LinkButton {
                    objectName:"scanUSB"
                    text:connectDialog.method==="sd"?"Выбрать папку":"Подключить"
                    primary:true
                    enabled:connectDialog.method!=="wifi" || (wifiHost.text.trim().length>0 && wifiPort.acceptableInput && wifiPassword.text.length>0)
                    onClicked:{
                        if(connectDialog.method==="usb") { connectDialog.close(); services.scanUSB() }
                        else if(connectDialog.method==="sd") { connectDialog.close(); sdDialog.open() }
                        else {
                            services.scanNetwork(wifiHost.text.trim(),Number(wifiPort.text),wifiPassword.text,connectDialog.firmware,connectDialog.firmware==="knulli"?"userdata":connectDialog.storage)
                            connectDialog.close()
                        }
                    }
                }
            }
        }
    }
    function biosLabel(state) {
        if(state==="files_present") return "Файлы найдены, содержимое не проверено"
        if(state==="some_files_present") return "Часть файлов найдена"
        if(state==="not_found_on_visible_storage") return "Не найдены на доступном разделе"
        if(state==="not_checked") return "Не проверялось для этого профиля"
        return "Не подтверждено"
    }
    function coreLabel(state) {
        if(state==="present") return "Найдено на доступном разделе"
        if(state==="not_found_on_visible_storage") return "Не найдено на видимом разделе; системный раздел может быть скрыт"
        return "Не подтверждено"
    }
    FileDialog {
        id:romFileDialog
        title:"Выберите свой ROM-файл"
        fileMode:FileDialog.OpenFile
        nameFilters:romWorkflow.fileFilters
        onAccepted:romWorkflow.selectFile(selectedFile)
    }
    Dialog {
        id:romSetupDialog
        objectName:"romSetupDialog"
        property bool autoInstallRequested:false
        property bool expandedDetails:false
        property bool closeAfterCancel:false
        property bool multiStage:false
        readonly property bool environmentStage:multiStage && (!romWorkflow.usbEnvironmentReady || romWorkflow.mode==="prepare_folder" || romWorkflow.mode==="inspect")
        readonly property bool sameUSB:services.deviceState==="scanned" && services.deviceTarget.kind==="adb" && services.deviceTarget.serial===romWorkflow.target.serial
        onClosed:{autoInstallRequested=false; expandedDetails=false; closeAfterCancel=false; multiStage=false}
        parent:Overlay.overlay; anchors.centerIn:parent; width:Math.min(560,win.width-40); modal:true
        padding:20; standardButtons:Dialog.NoButton
        closePolicy:romWorkflow.busy ? Popup.NoAutoClose : Popup.CloseOnEscape | Popup.CloseOnPressOutside
        header:Item { implicitHeight:0; visible:false }
        footer:Item { implicitHeight:0; visible:false }
        background:Panel { color:"#1b2733"; radius:15; border.color:"#3b4e5e" }
        enter:Transition { NumberAnimation { property:"opacity"; from:0; to:1; duration:170 } }
        exit:Transition { NumberAnimation { property:"opacity"; from:1; to:0; duration:120 } }
        contentItem:ColumnLayout {
            spacing:13
            RowLayout {
                Layout.fillWidth:true; spacing:12
                Rectangle {
                    Layout.preferredWidth:44; Layout.preferredHeight:44; radius:10; color:"#29443f"
                    Image { anchors.centerIn:parent; source:"icons/gamepad-2-active.svg"; width:26; height:26; sourceSize.width:104; sourceSize.height:104 }
                }
                ColumnLayout {
                    Layout.fillWidth:true; spacing:4
                    LabelText { objectName:"romStageTitle"; text:romSetupDialog.environmentStage?"Установка окружения":"Установка ROM"; font.pixelSize:21; font.weight:Font.Bold; Layout.fillWidth:true }
                    Caption { text:romWorkflow.gameTitle; Layout.fillWidth:true }
                }
                LinkButton {
                    objectName:"romCloseDialog"; text:""; Accessible.name:romWorkflow.busy?"Отменить":"Закрыть"
                    Layout.alignment:Qt.AlignTop; Layout.preferredWidth:32; Layout.preferredHeight:32
                    leftPadding:7; rightPadding:7; topPadding:7; bottomPadding:7; scale:1; hoverEnabled:true
                    contentItem:Image { source:"icons/queue-remove.svg"; fillMode:Image.PreserveAspectFit; sourceSize.width:72; sourceSize.height:72 }
                    background:Rectangle { radius:7; color:parent.hovered?"#2d3b49":"transparent" }
                    onClicked:{romSetupDialog.autoInstallRequested=false; if(romWorkflow.busy){romSetupDialog.closeAfterCancel=true;romWorkflow.cancel()}else romSetupDialog.close()}
                    SmoothTip { visible:parent.hovered; text:romWorkflow.busy?"Отменить":"Закрыть" }
                }
            }
            RowLayout {
                objectName:"romStageIndicator"; visible:romSetupDialog.multiStage
                Layout.fillWidth:true; spacing:8
                Repeater {
                    model:["1. Окружение","2. ROM"]
                    delegate:Rectangle {
                        required property int index
                        required property string modelData
                        Layout.fillWidth:true; Layout.preferredHeight:34; radius:8
                        color:(index===0 && romSetupDialog.environmentStage)||(index===1 && !romSetupDialog.environmentStage)?"#29443f":"#202d39"
                        border.color:index===0 && !romSetupDialog.environmentStage?"#4c8276":color
                        Text {
                            anchors.centerIn:parent; text:parent.index===0 && !romSetupDialog.environmentStage?"✓ Окружение":parent.modelData
                            font.pixelSize:12; font.weight:Font.DemiBold
                            color:parent.index===0 || !romSetupDialog.environmentStage?win.accent:win.muted
                        }
                    }
                }
            }
            Panel {
                visible:!!romWorkflow.spec.id
                Layout.fillWidth:true; Layout.preferredHeight:romSpecBody.implicitHeight+24
                color:"#202d39"; radius:10
                Column {
                    id:romSpecBody; x:12; y:12; width:parent.width-24; spacing:8
                    RowLayout {
                        width:parent.width; spacing:8
                        LabelText { text:romWorkflow.spec.name || ""; font.pixelSize:17; font.weight:Font.Bold; Layout.fillWidth:true }
                        LinkButton { objectName:"romDetailsToggle"; text:romSetupDialog.expandedDetails?"Скрыть":"Подробнее"; implicitHeight:28; font.pixelSize:11; onClicked:romSetupDialog.expandedDetails=!romSetupDialog.expandedDetails }
                    }
                    Caption {
                        objectName:"romEnvironmentSummary"
                        text:!romWorkflow.target.kind?"Подключите консоль или SD-карту":romWorkflow.busy && !romWorkflow.destination && romWorkflow.mode!=="transfer"?"Проверяем окружение…":romWorkflow.target.kind==="adb"?(romWorkflow.usbEnvironmentReady?"Окружение готово · "+(romWorkflow.environment.core_name || romWorkflow.spec.core):romWorkflow.canPrepareRomFolder?"Нужно создать ROM-папку":romWorkflow.environment.core_state!=="present"?"Ядро не найдено":romWorkflow.environment.emulator_state!=="present"?"RetroArch не найден":"Каталог ROM не подтверждён"):romWorkflow.target.kind==="knulli_wifi"?"Установка доступна через USB":romWorkflow.environment.core_state==="present"?"Ядро найдено":"Требуется проверка окружения"
                        color:romWorkflow.usbEnvironmentReady?win.accent:romWorkflow.canPrepareRomFolder?"#d5b989":win.muted
                        width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone
                    }
                    Caption {
                        objectName:"romMissingEnvironmentNotice"
                        visible:romSetupDialog.environmentStage && !romWorkflow.busy && !romWorkflow.usbEnvironmentReady && !romWorkflow.canPrepareRomFolder
                        text:!romWorkflow.environment.firmware?"Не удалось подтвердить окружение. Проверьте подключение и повторите проверку.":romWorkflow.environment.folderPreparationState==="alternate_core_available"?"В прошивке есть другое зарегистрированное ядро. Автоматический выбор не подтверждён.":romWorkflow.environment.core_state!=="present" || romWorkflow.environment.emulator_state!=="present"?"В этой версии KNULLI ядра и RetroArch входят в прошивку. Установка отдельного ядра через Link недоступна.":"Безопасное создание каталога не подтверждено для этой конфигурации."
                        color:"#d5b989"; width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone
                    }
                    Caption {
                        visible:["sd","wifi"].includes(romWorkflow.target.kind) && !romWorkflow.busy && !!romWorkflow.environment.firmware && (romWorkflow.environment.core_state!=="present" || romWorkflow.environment.emulator_state!=="present")
                        text:"Окружение не удалось подтвердить. Перенос ROM не гарантирует запуск; автоматическая установка ядра для этой прошивки пока не проверена."
                        color:"#d5b989"; width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone
                    }
                    Column {
                        visible:romSetupDialog.expandedDetails; width:parent.width; spacing:6
                        Caption { text:"Эмулятор / ядро: "+(romWorkflow.environment.core_name || romWorkflow.spec.emulator_hint || "—"); width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                        Caption { text:"Каталог ROM: "+(romWorkflow.environment.rom_directory || "Не проверен"); width:parent.width; wrapMode:Text.WrapAtWordBoundaryOrAnywhere; elide:Text.ElideNone }
                        Caption { text:"RetroArch: "+win.coreLabel(romWorkflow.environment.emulator_state || "unknown"); width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                        Caption { text:"BIOS: "+win.biosLabel(romWorkflow.environment.bios_state || "unknown"); width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                        Caption { visible:romWorkflow.spec.id==="gba"; text:"mGBA может запускать GBA без отдельного BIOS."; width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                    }
                }
            }
            Text {
                visible:!romWorkflow.spec.id; Layout.fillWidth:true; color:"#d5b989"; wrapMode:Text.WordWrap; font.pixelSize:14
                text:"Для этой платформы ещё нет проверенного профиля установки."
            }
            ColumnLayout {
                visible:!!romWorkflow.spec.id && !romSetupDialog.environmentStage; Layout.fillWidth:true; spacing:8
                Caption { text:"Автозагрузка недоступна. Добавьте свой ROM."; color:"#d5b989"; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                RowLayout {
                    Layout.fillWidth:true; spacing:8
                    LabelText { objectName:"romSelectedFileLabel"; text:romWorkflow.filename || "Файл ROM не выбран"; color:romWorkflow.filename?win.ink:win.muted; Layout.fillWidth:true; font.pixelSize:13 }
                    LinkButton {
                        objectName:"romSelectFile"; text:"Выбрать ROM"; enabled:!romWorkflow.busy
                        onClicked:{romSetupDialog.autoInstallRequested=false;if(romWorkflow.collectionFolder)romFileDialog.currentFolder=romWorkflow.collectionFolderUrl;romFileDialog.open()}
                    }
                }
                Caption {
                    visible:!!romWorkflow.collectionFolder && ["searching","not-found","ambiguous","invalid","error"].includes(romWorkflow.collectionState)
                    text:romWorkflow.collectionState==="searching"?"Ищем ROM в последней папке…":romWorkflow.collectionState==="ambiguous"?"Несколько совпадений — выберите файл.":romWorkflow.collectionState==="not-found"?"В последней папке ROM не найден.":"Выберите ROM вручную."
                    color:win.muted; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone
                }
            }
            ColumnLayout {
                visible:romSetupDialog.environmentStage; Layout.fillWidth:true; spacing:8
                Text {
                    objectName:"romEnvironmentStagePlan"
                    text:romWorkflow.canPrepareRomFolder?"Link создаст зарегистрированную ROM-папку. После проверки окружения начнётся этап установки ROM.":"Установка ROM продолжится только после успешной проверки окружения."
                    color:win.ink; Layout.fillWidth:true; wrapMode:Text.WordWrap; font.pixelSize:13
                }
                LinkField { visible:romWorkflow.canPrepareRomFolder; text:romWorkflow.environment.rom_directory || ""; readOnly:true; selectByMouse:true; Layout.fillWidth:true; font.pixelSize:12 }
                ScanTrack { visible:romWorkflow.busy; Layout.fillWidth:true; active:romWorkflow.busy }
            }
            Text { visible:!!romWorkflow.message && romWorkflow.message!=="Проверка доступного окружения завершена"; text:romWorkflow.message; color:romWorkflow.destination?win.accent:win.muted; Layout.fillWidth:true; wrapMode:Text.WrapAtWordBoundaryOrAnywhere; textFormat:Text.PlainText; font.pixelSize:13 }
            LinkField { visible:!!romWorkflow.destination; text:romWorkflow.destination; readOnly:true; selectByMouse:true; Layout.fillWidth:true; implicitHeight:30; font.pixelSize:11; padding:6 }
            TransferTrack { visible:romWorkflow.mode==="transfer" || !!romWorkflow.destination; Layout.fillWidth:true; percent:romWorkflow.percent }
            Rectangle { Layout.fillWidth:true; Layout.preferredHeight:1; color:win.border }
            RowLayout {
                Layout.fillWidth:true; spacing:8
                Item { Layout.fillWidth:true }
                LinkButton {
                    text:"Устройства"; visible:!!romWorkflow.spec.id && !romWorkflow.target.kind
                    onClicked:{romSetupDialog.close();win.page="device"}
                }
                LinkButton {
                    objectName:"romCheckEnvironment"; text:"Проверить"
                    visible:!!romWorkflow.spec.id && romWorkflow.target.kind==="wifi"
                    enabled:!romWorkflow.busy && !packages.installing
                    onClicked:{romPasswordDialog.inspectOnly=true;romPasswordDialog.open()}
                }
                LinkButton {
                    objectName:"romPrepareFolderButton"; visible:romSetupDialog.environmentStage && romWorkflow.canPrepareRomFolder
                    text:"Установить окружение"; primary:true
                    enabled:!romWorkflow.busy && !packages.installing && romSetupDialog.sameUSB
                    onClicked:romWorkflow.prepareFolderUSB(romWorkflow.target.serial)
                }
                LinkButton {
                    objectName:"romRetryEnvironment"; visible:romSetupDialog.environmentStage && !romWorkflow.canPrepareRomFolder
                    text:"Проверить снова"; primary:true; enabled:!romWorkflow.busy && !packages.installing && romSetupDialog.sameUSB
                    onClicked:romWorkflow.recheckUSB(romWorkflow.target.serial)
                }
                LinkButton {
                    objectName:"romInstallButton"; text:["sd","wifi"].includes(romWorkflow.target.kind)?"Перенести ROM":"Установить на консоль"; primary:enabled
                    visible:!!romWorkflow.spec.id && !romSetupDialog.environmentStage
                    enabled:!!romWorkflow.filename && (["sd","wifi"].includes(romWorkflow.target.kind) || romWorkflow.usbEnvironmentReady) && !romWorkflow.busy && !packages.installing && !romWorkflow.destination
                    onClicked:{
                        if(romWorkflow.target.kind==="sd")romWorkflow.transferSD()
                        else if(romWorkflow.target.kind==="adb")romWorkflow.transferUSB()
                        else { romPasswordDialog.inspectOnly=false;romPasswordDialog.open() }
                    }
                }
            }
        }
    }
    Dialog {
        id:romPasswordDialog
        property bool inspectOnly:false
        parent:Overlay.overlay; anchors.centerIn:parent; width:430; modal:true
        padding:20; standardButtons:Dialog.NoButton
        header:Item { implicitHeight:0; visible:false }
        footer:Item { implicitHeight:0; visible:false }
        background:Panel { color:"#1b2733"; radius:15; border.color:"#3b4e5e" }
        contentItem:ColumnLayout {
            spacing:12
            LabelText { text:romPasswordDialog.inspectOnly?"Проверка по SFTP":"Передача ROM по SFTP"; font.pixelSize:19; font.weight:Font.Bold; Layout.fillWidth:true }
            Caption { text:services.deviceLabel; Layout.fillWidth:true }
            LinkField { id:romPassword; placeholderText:"Пароль SFTP (muos)"; echoMode:TextInput.Password; Layout.fillWidth:true }
            RowLayout {
                Layout.fillWidth:true
                Item { Layout.fillWidth:true }
                LinkButton { text:"Отмена"; onClicked:{romPassword.clear();romPasswordDialog.reject()} }
                LinkButton { text:"Продолжить"; primary:true; enabled:romPassword.text.length>0; onClicked:{romWorkflow.wifi(romPassword.text,romPasswordDialog.inspectOnly);romPassword.clear();romPasswordDialog.close()} }
            }
        }
        onRejected:romPassword.clear()
    }
    Connections {
        target:romWorkflow
        function onChanged() {
            if(romSetupDialog.visible && romWorkflow.target.kind==="adb" && !romWorkflow.busy && !romWorkflow.usbEnvironmentReady && !romWorkflow.destination)
                romSetupDialog.multiStage=true
            if(romSetupDialog.visible && romSetupDialog.autoInstallRequested && !romWorkflow.busy &&
               romWorkflow.collectionState==="found" && romWorkflow.sourceReady && romWorkflow.usbEnvironmentReady &&
               services.deviceState==="scanned" && services.deviceTarget.serial===romWorkflow.target.serial &&
               !packages.installing && !romWorkflow.destination) {
                romSetupDialog.autoInstallRequested=false
                Qt.callLater(function(){if(romSetupDialog.visible && services.deviceState==="scanned" && services.deviceTarget.serial===romWorkflow.target.serial && !packages.installing)romWorkflow.transferUSB()})
            }
            if(romWorkflow.destination && !romWorkflow.busy && services.deviceState==="scanned" && services.deviceTarget.kind==="adb") services.refreshDevice()
            if(romSetupDialog.visible && romSetupDialog.closeAfterCancel && !romWorkflow.busy)romSetupDialog.close()
        }
        function onFingerprintRequested(addr,fp) {
            fingerprintDialog.romRequest=true
            fingerprintDialog.installRequest=false
            fingerprintDialog.deviceAddress=addr
            fingerprintDialog.fingerprint=fp
            fingerprintDialog.open()
        }
    }
    Dialog {
        id: providerWarning
        objectName:"providerWarning"
        property var game:({})
        parent:Overlay.overlay; anchors.centerIn:parent; width:500; modal:true
        padding:20; standardButtons:Dialog.NoButton
        header:Item { implicitHeight:0; visible:false }
        footer:Item { implicitHeight:0; visible:false }
        background:Panel { color:"#1b2733"; radius:15; border.color:"#3b4e5e" }
        enter:Transition { NumberAnimation { property:"opacity"; from:0; to:1; duration:170 } }
        exit:Transition { NumberAnimation { property:"opacity"; from:1; to:0; duration:120 } }
        contentItem:ColumnLayout {
            spacing:13
            RowLayout {
                Layout.fillWidth:true; spacing:12
                Rectangle {
                    Layout.preferredWidth:42; Layout.preferredHeight:42; radius:10; color:"#493e2b"
                    Image { anchors.centerIn:parent; source:"icons/status-alert.svg"; width:22; height:22; sourceSize.width:88; sourceSize.height:88 }
                }
                ColumnLayout {
                    Layout.fillWidth:true; spacing:3
                    LabelText { text:providerWarning.game.source==="OldBits"?"Внешняя установка OldBits":"Внешний источник ROM"; Layout.fillWidth:true; font.pixelSize:19; font.weight:Font.Bold }
                    Caption { text:providerWarning.game.title || ""; Layout.fillWidth:true }
                }
            }
            Text {
                Layout.fillWidth:true; color:win.ink; wrapMode:Text.WordWrap; font.pixelSize:14; textFormat:Text.PlainText
                text: providerWarning.game.source==="OldBits" ?
                    "Порт распространяется через OldBits Hub. Link не получил официальный отдельный архив с проверяемой контрольной суммой и не может подтвердить совместимость с вашей консолью."
                    : "Это ROM-образ игры, а не готовый порт для ARM. Для запуска потребуется подходящий эмулятор и совместимое устройство. Link не подтверждает целостность файла или право на его скачивание."
            }
            Text {
                Layout.fillWidth:true; color:"#d5b989"; wrapMode:Text.WordWrap; font.pixelSize:13; textFormat:Text.PlainText
                text:"Откроется страница источника в браузере. Автоматическая загрузка и установка в Link не запустятся. Используйте только файлы, на получение которых у вас есть право."
            }
            Rectangle { Layout.fillWidth:true; Layout.preferredHeight:1; color:win.border }
            RowLayout {
                Layout.fillWidth:true; spacing:9
                Item { Layout.fillWidth:true }
                LinkButton { objectName:"cancelProviderWarning"; text:"Отмена"; onClicked:providerWarning.reject() }
                LinkButton {
                    objectName:"openProviderPage"; text:"Открыть страницу"; primary:true
                    enabled:win.validProviderPage(providerWarning.game)
                    onClicked:providerWarning.accept()
                }
            }
        }
        onAccepted: if(win.validProviderPage(game)) Qt.openUrlExternally(game.info)
    }
    Dialog {
        id: deletePackageDialog
        objectName:"deletePackageDialog"
        property var ids:[]
        parent:Overlay.overlay; anchors.centerIn:parent; width:460; modal:true
        padding:20; standardButtons:Dialog.NoButton
        header:Item { implicitHeight:0; visible:false }
        footer:Item { implicitHeight:0; visible:false }
        background:Panel { color:"#1b2733"; radius:15; border.color:"#3b4e5e" }
        enter:Transition { NumberAnimation { property:"opacity"; from:0; to:1; duration:170 } }
        exit:Transition { NumberAnimation { property:"opacity"; from:1; to:0; duration:120 } }
        contentItem:ColumnLayout {
            spacing:13
            RowLayout {
                Layout.fillWidth:true; spacing:12
                Rectangle {
                    Layout.preferredWidth:42; Layout.preferredHeight:42; radius:10; color:"#45323b"
                    Image { anchors.centerIn:parent; source:"icons/trash.svg"; width:22; height:22; sourceSize.width:88; sourceSize.height:88 }
                }
                LabelText { text:"Удалить с ПК?"; Layout.fillWidth:true; font.pixelSize:20; font.weight:Font.Bold }
            }
            Text { text: "Будет удалено сохранённых ZIP-пакетов: "+deletePackageDialog.ids.length+". Игры и файлы на консоли не изменятся."; color:win.muted; wrapMode:Text.WordWrap; font.pixelSize:14; Layout.fillWidth:true; textFormat:Text.PlainText }
            Rectangle { Layout.fillWidth:true; Layout.preferredHeight:1; color:win.border }
            RowLayout {
                Layout.fillWidth:true; spacing:9
                Item { Layout.fillWidth:true }
                LinkButton { objectName:"cancelDelete"; text:"Отмена"; onClicked:deletePackageDialog.reject() }
                Button {
                    id: confirmDelete
                    objectName:"confirmDelete"
                    text:"Удалить с ПК"; implicitHeight:38
                    leftPadding:14; rightPadding:14; font.pixelSize:13; font.weight:Font.DemiBold
                    contentItem:Text { text:confirmDelete.text; font:confirmDelete.font; color:"#fff0f2"; horizontalAlignment:Text.AlignHCenter; verticalAlignment:Text.AlignVCenter }
                    background:Rectangle { radius:9; color:confirmDelete.hovered?"#ab5666":"#854954"; Behavior on color { ColorAnimation { duration:140 } } }
                    onClicked:deletePackageDialog.accept()
                }
            }
        }
        onAccepted:packages.removeCached(ids)
    }
    LinkDialog {
        id:hubRemoveDialog
        objectName:"hubRemoveDialog"; width:Math.min(490,win.width-40)
        contentItem:ColumnLayout {
            spacing:13
            RowLayout {
                Layout.fillWidth:true; spacing:12
                Rectangle { Layout.preferredWidth:42; Layout.preferredHeight:42; radius:10; color:"#45323b"; Image { anchors.centerIn:parent; source:"icons/trash.svg"; width:22; height:22; sourceSize.width:88; sourceSize.height:88 } }
                LabelText { text:"Удалить AnberHub?"; font.pixelSize:20; font.weight:Font.Bold; Layout.fillWidth:true }
            }
            Text { text:"Link проверит принадлежащие AnberHub файлы и уберёт их из Ports, сохранив резервную копию. Игры, прошивка и пользовательские данные не удаляются."; color:win.ink; wrapMode:Text.WordWrap; Layout.fillWidth:true; font.pixelSize:14 }
            Caption { objectName:"hubRemovalStatus"; text:packages.hubRemovalState==="checking"?"Проверяем состав установки...":packages.hubRemovalState==="eligible"?"Файлы релиза проверены. Можно удалить.":packages.hubRemovalState==="blocked"?"Удаление недоступно: "+packages.hubRemovalReason:"Ожидание проверки."; color:packages.hubRemovalState==="eligible"?win.accent:"#d5b989"; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            Rectangle { Layout.fillWidth:true; Layout.preferredHeight:1; color:win.border }
            RowLayout {
                Layout.fillWidth:true; Item { Layout.fillWidth:true }
                LinkButton { objectName:"cancelHubRemove"; text:"Отмена"; onClicked:hubRemoveDialog.reject() }
                Button {
                    id:hubRemoveConfirm
                    objectName:"confirmHubRemove"
                    text:"Удалить"; enabled:packages.hubRemovalState==="eligible"
                    implicitHeight:38; leftPadding:14; rightPadding:14; font.pixelSize:13; font.weight:Font.DemiBold
                    contentItem:Text { text:hubRemoveConfirm.text; font:hubRemoveConfirm.font; color:hubRemoveConfirm.enabled?"#fff0f2":win.muted; horizontalAlignment:Text.AlignHCenter; verticalAlignment:Text.AlignVCenter }
                    background:Rectangle { radius:9; color:!hubRemoveConfirm.enabled?"#232a34":hubRemoveConfirm.hovered?"#ab5666":"#854954"; Behavior on color { ColorAnimation { duration:140 } } }
                    onClicked:hubRemoveDialog.accept()
                }
            }
        }
        onAccepted:if(win.usbStageSupported && services.deviceTarget.hubPresent)packages.removeHubUSB(services.deviceTarget.serial)
    }
    LinkDialog {
        id:updateConfirm; objectName:"verifiedUpdateConfirm"; width:Math.min(520,win.width-40)
        property var records:[]
        property string serial:""
        contentItem:ColumnLayout {
            spacing:13
            LabelText { text:"Обновить выбранные порты?"; font.pixelSize:20; font.weight:Font.Bold; Layout.fillWidth:true }
            Caption { text:"Подтверждённых обновлений: "+updateConfirm.records.length; Layout.fillWidth:true }
            Text { text:"Link последовательно проверит оба официальных ZIP и полное содержимое старого порта. Изменённые файлы или сохранения остановят замену. Старая версия будет сохранена в резервной папке."; color:win.ink; Layout.fillWidth:true; wrapMode:Text.WordWrap; font.pixelSize:14 }
            RowLayout {
                Layout.fillWidth:true
                Item { Layout.fillWidth:true }
                LinkButton { text:"Отмена"; onClicked:updateConfirm.reject() }
                LinkButton { objectName:"confirmVerifiedUpdate"; text:"Обновить"; primary:true; enabled:win.usbStageSupported && services.deviceTarget.serial===updateConfirm.serial && updateConfirm.records.length>0; onClicked:updateConfirm.accept() }
            }
        }
        onAccepted:if(win.usbStageSupported && services.deviceTarget.serial===serial)packages.applyUpdatesUSB(serial,records)
    }
    LinkDialog {
        id:batchDeleteDialog; objectName:"batchDeleteDialog"; width:Math.min(560,win.width-40)
        property string serial:""
        readonly property var eligibleIds:(packages.batchRemoval.items || []).filter(x=>x.eligible).map(x=>x.id)
        onRejected:packages.cancelBatchCheck()
        contentItem:ColumnLayout {
            spacing:13
            LabelText { text:"Удалить выбранные игры?"; font.pixelSize:20; font.weight:Font.Bold; Layout.fillWidth:true }
            Caption { text:packages.batchRemoval.state==="checking"?"Проверяем выбранные игры…":"Будут перемещены в резервные папки: "+batchDeleteDialog.eligibleIds.length+". Недоступные записи останутся на консоли."; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            ScanTrack { visible:packages.batchRemoval.state==="checking"; Layout.fillWidth:true; active:visible; completed:packages.batchRemoval.done || 0; total:packages.batchRemoval.total || 0 }
            ListView {
                objectName:"batchPlanList"; Layout.fillWidth:true; Layout.preferredHeight:Math.min(220,((packages.batchRemoval.items || []).length)*52)
                visible:count>0; model:packages.batchRemoval.items || []; clip:true; spacing:3
                ScrollBar.vertical:ScrollBar {}
                delegate:Rectangle {
                    required property var modelData
                    width:ListView.view.width-6; height:48; radius:6; color:"#202d39"
                    Column {
                        anchors.fill:parent; anchors.margins:8; spacing:3
                        LabelText { text:modelData.title; width:parent.width; font.pixelSize:13 }
                        Caption { text:modelData.eligible?"Проверено · в очередь удаления":modelData.reason || "Недоступно"; width:parent.width; color:modelData.eligible?win.accent:"#d5b989" }
                    }
                }
            }
            Text { visible:!!packages.batchRemoval.reason; text:packages.batchRemoval.reason || ""; color:"#d5b989"; Layout.fillWidth:true; wrapMode:Text.WordWrap }
            RowLayout {
                Layout.fillWidth:true
                Item { Layout.fillWidth:true }
                LinkButton { text:"Отмена"; onClicked:batchDeleteDialog.reject() }
                Button {
                    objectName:"confirmBatchDelete"; text:"Удалить ("+batchDeleteDialog.eligibleIds.length+")"
                    enabled:packages.batchRemoval.state==="ready" && batchDeleteDialog.eligibleIds.length>0 && win.usbStageSupported && services.deviceTarget.serial===batchDeleteDialog.serial
                    implicitHeight:38; leftPadding:14; rightPadding:14; font.pixelSize:13; font.weight:Font.DemiBold
                    contentItem:Text { text:parent.text; font:parent.font; color:parent.enabled?"#fff0f2":win.muted; horizontalAlignment:Text.AlignHCenter; verticalAlignment:Text.AlignVCenter }
                    background:Rectangle { radius:9; color:parent.enabled?"#854954":"#232a34" }
                    onClicked:batchDeleteDialog.accept()
                }
            }
        }
        onAccepted:if(win.usbStageSupported && services.deviceTarget.serial===serial)packages.removeBatchUSB(serial,eligibleIds)
    }
    LinkDialog {
        id:gameRemoveDialog
        objectName:"gameRemoveDialog"; width:Math.min(500,win.width-40)
        property var record:({})
        property string serial:""
        readonly property bool ready:packages.gameRemoval.state==="eligible" && packages.gameRemoval.serial===serial && packages.gameRemoval.record && packages.gameRemoval.record.id===record.id
        contentItem:ColumnLayout {
            spacing:13
            LabelText { text:"Удалить с консоли?"; font.pixelSize:20; font.weight:Font.Bold; Layout.fillWidth:true }
            Caption { text:gameRemoveDialog.record.title || ""; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            Text { text:packages.gameRemoval.state==="checking"?"Проверяем точные файлы игры…":gameRemoveDialog.ready?"Игра исчезнет из библиотеки. Файлы будут перемещены в резервную папку на консоли; сохранения не удаляются.":packages.gameRemoval.reason || "Удаление недоступно"; color:win.ink; Layout.fillWidth:true; wrapMode:Text.WordWrap; font.pixelSize:14 }
            RowLayout {
                Layout.fillWidth:true
                Item { Layout.fillWidth:true }
                LinkButton { text:"Отмена"; onClicked:gameRemoveDialog.reject() }
                Button {
                    objectName:"confirmGameRemoval"; text:"Удалить"; enabled:gameRemoveDialog.ready && services.deviceTarget.serial===gameRemoveDialog.serial && win.usbStageSupported
                    implicitHeight:38; leftPadding:14; rightPadding:14; font.pixelSize:13; font.weight:Font.DemiBold
                    contentItem:Text { text:"Удалить"; color:parent.enabled?"#fff0f2":win.muted; horizontalAlignment:Text.AlignHCenter; verticalAlignment:Text.AlignVCenter }
                    background:Rectangle { radius:9; color:parent.enabled?"#854954":"#232a34" }
                    onClicked:gameRemoveDialog.accept()
                }
            }
        }
        onAccepted: if(ready && services.deviceTarget.serial===serial && win.usbStageSupported)packages.removeGameUSB(serial,record.id)
    }
    LinkDialog {
        id:hubConfirm
        objectName:"hubConfirm"; width:Math.min(480,win.width-40)
        contentItem:ColumnLayout {
            spacing:13
            LabelText { text:"Установить AnberHub"; font.pixelSize:20; font.weight:Font.Bold; Layout.fillWidth:true }
            Text { text:"Link проверит локальный ARM64-релиз и скопирует файлы AnberHub в Ports. Существующую установку, прошивку, игры и сохранения не перезаписывает."; color:win.ink; font.pixelSize:14; wrapMode:Text.WordWrap; Layout.fillWidth:true }
            RowLayout { Layout.fillWidth:true; Item { Layout.fillWidth:true } LinkButton { text:"Отмена"; onClicked:hubConfirm.reject() } LinkButton { objectName:"confirmHubInstall"; text:"Установить"; primary:true; onClicked:hubConfirm.accept() } }
        }
        onAccepted:if(win.usbStageSupported && !services.deviceTarget.hubPresent)packages.installHubUSB(services.deviceTarget.serial)
    }
    LinkDialog {
        id:installConfirm
        objectName:"installConfirm"
        property var ids:[]
        property var target:({})
        property string destination:""
        property string method:"direct"
        property bool directAllowed:false
        width:Math.min(500,win.width-40)
        contentItem:ColumnLayout {
            spacing:13
            LabelText { text:installConfirm.method==="direct"?"Установка на консоль":"Передача ZIP-пакетов"; font.pixelSize:20; font.weight:Font.Bold; Layout.fillWidth:true }
            Caption { text:"Пакетов: "+installConfirm.ids.length+" · "+installConfirm.destination; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            Text { text:installConfirm.method==="direct"?"Link проверит совместимость, зависимости и содержимое каждого пакета, распакует поддерживаемые порты и проверит файлы. Открывать PortMaster не нужно. Если порту нужна особая настройка, установка остановится.":"ZIP будет проверен и скопирован в папку autoinstall. Для установки затем необходимо запустить PortMaster."; color:win.ink; wrapMode:Text.WordWrap; Layout.fillWidth:true; font.pixelSize:14 }
            RowLayout {
                visible:installConfirm.target.kind==="adb"; Layout.fillWidth:true; spacing:8
                LinkButton { text:"Установить напрямую"; selected:installConfirm.method==="direct"; enabled:installConfirm.directAllowed; onClicked:installConfirm.method="direct" }
                LinkButton { text:"В очередь PortMaster"; selected:installConfirm.method==="stage"; onClicked:installConfirm.method="stage" }
            }
            Rectangle { Layout.fillWidth:true; Layout.preferredHeight:1; color:win.border }
            RowLayout {
                Layout.fillWidth:true; Item { Layout.fillWidth:true }
                LinkButton { text:"Отмена"; onClicked:installConfirm.reject() }
                LinkButton { objectName:"confirmInstall"; text:installConfirm.method==="direct"?"Установить":"Перенести"; primary:true; onClicked:installConfirm.accept() }
            }
        }
        onAccepted: {
            if(target.kind==="sd") packages.stageSD(ids,target.path)
            else if(target.kind==="wifi") installPasswordDialog.open()
            else if(target.kind==="adb" && win.usbStageSupported && services.deviceTarget.serial===target.serial) {
                if(method==="direct")packages.installUSB(ids,target.serial);else packages.stageUSB(ids,target.serial)
            }
        }
    }
    LinkDialog {
        id:installPasswordDialog
        width:Math.min(430,win.width-40)
        contentItem:ColumnLayout {
            spacing:12
            LabelText { text:"Подключение для переноса"; font.pixelSize:20; font.weight:Font.Bold; Layout.fillWidth:true }
            Caption { text:installConfirm.destination; Layout.fillWidth:true }
            LinkField { id:installPassword; placeholderText:"Пароль SFTP"; echoMode:TextInput.Password; Layout.fillWidth:true }
            RowLayout {
                Layout.fillWidth:true; Item { Layout.fillWidth:true }
                LinkButton { text:"Отмена"; onClicked:installPasswordDialog.reject() }
                LinkButton { text:"Перенести пакеты"; primary:true; enabled:installPassword.text.length>0; onClicked:{packages.stageWiFi(installConfirm.ids,installConfirm.target.host,installConfirm.target.port,installPassword.text,installConfirm.target.storage);installPasswordDialog.close()} }
            }
        }
        onClosed:installPassword.clear()
    }
    LinkDialog {
        id:fingerprintDialog
        objectName:"fingerprintDialog"
        property bool installRequest:false
        property bool romRequest:false
        property string deviceAddress:""
        property string fingerprint:""
        width:Math.min(510,win.width-40)
        closePolicy:Popup.NoAutoClose
        contentItem:ColumnLayout {
            spacing:13
            LabelText { text:"Проверка ключа устройства"; font.pixelSize:20; font.weight:Font.Bold; Layout.fillWidth:true }
            Caption { text:fingerprintDialog.deviceAddress; Layout.fillWidth:true; wrapMode:Text.WrapAnywhere; elide:Text.ElideNone }
            Text { text:"Сверьте отпечаток ключа с вашей консолью. Подтверждайте только известное устройство."; color:win.ink; wrapMode:Text.WordWrap; Layout.fillWidth:true; font.pixelSize:14 }
            Rectangle {
                Layout.fillWidth:true; Layout.preferredHeight:fpText.implicitHeight+24; radius:9; color:"#18222e"; border.color:win.border
                Text { id:fpText; anchors.left:parent.left; anchors.right:parent.right; anchors.top:parent.top; anchors.margins:12; text:fingerprintDialog.fingerprint; color:win.accent; wrapMode:Text.WrapAnywhere; font.pixelSize:13; textFormat:Text.PlainText }
            }
            Rectangle { Layout.fillWidth:true; Layout.preferredHeight:1; color:win.border }
            RowLayout {
                Layout.fillWidth:true; Item { Layout.fillWidth:true }
                LinkButton { text:"Отмена"; onClicked:fingerprintDialog.reject() }
                LinkButton { objectName:"approveFingerprint"; text:"Подтвердить"; primary:true; onClicked:fingerprintDialog.accept() }
            }
        }
        onAccepted: fingerprintDialog.romRequest ? romWorkflow.approveFingerprint(true) : fingerprintDialog.installRequest ? packages.approveFingerprint(true) : services.approveFingerprint(true)
        onRejected: fingerprintDialog.romRequest ? romWorkflow.approveFingerprint(false) : fingerprintDialog.installRequest ? packages.approveFingerprint(false) : services.approveFingerprint(false)
    }
    Connections {
        target: services
        function onFingerprintRequested(addr, fp) {
            fingerprintDialog.romRequest=false
            fingerprintDialog.installRequest=false
            fingerprintDialog.deviceAddress=addr
            fingerprintDialog.fingerprint=fp
            fingerprintDialog.open()
        }
        function onError(message) { if(fingerprintDialog.visible) fingerprintDialog.close(); win.demoMessage(message) }
    }
    LinkDialog {
        id:notice
        objectName:"mainNotice"
        property alias text:noticeText.text
        property string detail:""
        width:Math.min(460,win.width-40)
        contentItem:ColumnLayout {
            spacing:13
            LabelText { text:"AnberHub Link"; font.pixelSize:19; font.weight:Font.Bold; Layout.fillWidth:true }
            Text { id:noticeText; Layout.fillWidth:true; color:win.ink; wrapMode:Text.WrapAtWordBoundaryOrAnywhere; font.pixelSize:14; textFormat:Text.PlainText }
            ColumnLayout {
                visible:!!notice.detail
                Layout.fillWidth:true; spacing:6
                Caption { text:"Резервная папка"; color:win.accent; Layout.fillWidth:true }
                Rectangle {
                    Layout.fillWidth:true; Layout.preferredHeight:noticePath.implicitHeight+18
                    radius:7; color:"#131b24"; border.color:win.border
                    TextEdit { id:noticePath; anchors.fill:parent; anchors.margins:9; text:notice.detail; color:win.ink; font.pixelSize:12; font.family:"Consolas"; readOnly:true; selectByMouse:true; wrapMode:TextEdit.WrapAnywhere; textFormat:TextEdit.PlainText }
                }
            }
            RowLayout { Layout.fillWidth:true; Item { Layout.fillWidth:true } LinkButton { text:"Закрыть"; primary:true; onClicked:notice.close() } }
        }
    }
}
