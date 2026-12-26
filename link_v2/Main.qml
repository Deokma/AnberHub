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
    property string bridgeLayout: "library"
    property string libraryLayout: "table"
    property string portraitLayout: "cinematic" // selected portrait presentation
    property string portraitDetailLayout: portraitLayout
    function portraitSource(sourceName) { return sourceName==="OldBits" || sourceName==="RomsFun" }
    function sourceStatus(game,compact) {
        const status=String(game.status || "").toLowerCase()
        if(game.source==="RomsFun") return compact ? "Каталог" : "Метаданные"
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
    readonly property int displayedQueueCount: Math.max(0,queuedCount-(queueFlight.inTransit?1:0))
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
    readonly property string selectedJobState: { const revision=queueRevision; return selectedCached ? "complete" : selectedJobIndex>=0 ? queue.get(selectedJobIndex).gameState : "" }
    readonly property int selectedJobProgress: { const revision=queueRevision; return selectedCached ? 100 : selectedJobIndex>=0 ? queue.get(selectedJobIndex).gameProgress : 0 }
    readonly property var catalogNetwork: services.connectivity
    property bool romsfunReconnectPending: false
    Component.onCompleted: if(catalogNetwork) catalogNetwork.setActive(page==="market")
    Connections {
        target: win.catalogNetwork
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
            if(win.romsfunReconnectPending && services.romsfunState!=="busy") {
                win.romsfunReconnectPending=false
                if(services.romsfunState!=="complete" && win.source==="RomsFun" &&
                   win.page==="market" && !win.catalogNetwork.offline)
                    Qt.callLater(function() { services.checkRomsfun() })
            }
        }
    }
    property var result: source==="RomsFun" ? romsfunResult() : source==="Отслеживаемые" ? watchlistResult() : backend.catalog(source, query, readyOnly, limit)
    function watchlistResult() {
        let q=query.trim().toLowerCase()
        let rows=watchlist.entries.filter(g=>(!q || g.title.toLowerCase().includes(q)) && (!readyOnly || g.ready))
        return {items:rows.slice(0,limit),total:rows.length}
    }
    function romsfunCountLabel() {
        if(!services.romsfunHasCommittedPage) return services.romsfunState==="busy" ? "Загрузка…" : "Нет данных"
        let first=services.romsfunStart, last=services.romsfunEnd, total=services.romsfunTotal
        let range=first>=0 && last>=0 ? (first===last ? String(first) : first+"–"+last) : String(services.romsfunGames.length)+" на странице"
        if(total>=0) range += " из "+ total
        if(query.trim()) range=win.result.total+" найдено · "+range
        return range
    }
    function romsfunResult() {
        let q=query.trim().toLowerCase()
        let rows=services.romsfunGames.filter(g=>!q || g.title.toLowerCase().includes(q))
        return {items:rows.slice(0,limit),total:rows.length}
    }
    property var selected: ({})
    property string returnPage: "market"
    property real returnScroll: 0
    readonly property string activePage: page === "port" ? returnPage : page
    property bool sidebarHidden: false
    readonly property bool canHideSidebar: page === "market" || page === "library" || page === "port"
    property real sidebarWidth: canHideSidebar && sidebarHidden ? 0 : 218
    Behavior on sidebarWidth { NumberAnimation { duration: 270; easing.type: Easing.InOutCubic } }
    Settings { category: "interface"; property alias menuHidden: win.sidebarHidden }
    Shortcut { sequence: "Ctrl+B"; enabled: win.canHideSidebar; onActivated: win.sidebarHidden=!win.sidebarHidden }
    onPageChanged: {
        if(catalogNetwork) catalogNetwork.setActive(page==="market")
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
    function demoMessage(message) { notice.text = message; notice.open() }
    function openGame(game) {
        returnPage = page
        returnScroll = scroll.contentItem.contentY
        selected = game
        page = "port"
    }
    function backFromPort() {
        page = returnPage
        Qt.callLater(function() { scroll.contentItem.contentY=returnScroll })
    }
    Shortcut { sequence: "Alt+Left"; enabled: win.page==="port"; onActivated: win.backFromPort() }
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

    function requestDelete(ids) {
        const verified=ids.filter(id=>packages.cachedIds.includes(id))
        if(!verified.length || packages.cacheBusy || packages.installing) return
        deletePackageDialog.ids=verified
        deletePackageDialog.open()
    }
    function canInstallIds(ids) {
        const cached=packages.cachedIds
        if(services.deviceState!=="scanned" || !services.deviceTarget.kind || romWorkflow.busy || packages.installing || packages.cacheBusy || !ids.length || !ids.every(id=>cached.includes(id))) return false
        const rows=backend.cachedLibrary(ids)
        return rows.length===ids.length && rows.every(g=>g.canStage)
    }
    function requestInstall(ids) {
        if(!canInstallIds(ids)) return
        installConfirm.ids=ids.slice()
        installConfirm.target=Object.assign({},services.deviceTarget)
        installConfirm.destination=services.deviceLabel
        installConfirm.open()
    }
    Connections {
        target: packages
        function onRemoved(gameId) {
            const index=win.queueIndex(gameId)
            if(index>=0) { queue.remove(index); win.queueRevision++ }
            libraryPage.selectedIds=libraryPage.selectedIds.filter(id=>id!==gameId)
        }
        function onCacheChanged() { libraryPage.selectedIds=libraryPage.selectedIds.filter(id=>packages.cachedIds.includes(id)) }
        function onOperationFailed(message) { win.demoMessage(message) }
        function onInstallFinished(rows) { win.demoMessage("Передано пакетов: "+rows.length+". PortMaster обработает их из autoinstall на консоли; проверьте установку после запуска.") }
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
    component PCSelection: CheckBox {
        id: pcCheck
        required property string gameId
        checked: libraryPage.selectedIds.includes(gameId)
        visible: libraryPage.location==="pc"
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
        LinkButton {
            objectName: "libraryUpdate_"+libActions.suffix
            text: libActions.game.pcCached ? "Установить" : "Обновить"; enabled: libActions.game.pcCached ? win.canInstallIds([libActions.game.id]) : services.preview && libActions.game.updateAvailable; primary: enabled
            implicitHeight: 32; font.pixelSize: 12; leftPadding: 10; rightPadding: 10
            onClicked: libActions.game.pcCached ? win.requestInstall([libActions.game.id]) : libraryPage.mockAction(libActions.game,"Обновить")
        }
        LinkButton {
            id: libRemove
            enabled: libActions.game.pcCached ? !packages.cacheBusy && !packages.installing : services.preview
            objectName: "libraryRemove_"+libActions.suffix
            text: ""; Accessible.name: "Удалить игру (демо)"; hoverEnabled: true
            Layout.preferredWidth: 34; Layout.preferredHeight: 32
            topPadding: 8; bottomPadding: 8; leftPadding: 8; rightPadding: 8
            contentItem: Image { source: libActions.game.pcCached ? "icons/trash.svg" : "icons/queue-remove.svg"; fillMode: Image.PreserveAspectFit; sourceSize.width: 64; sourceSize.height: 64 }
            onClicked: libActions.game.pcCached ? win.requestDelete([libActions.game.id]) : libraryPage.mockAction(libActions.game,"Удалить")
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
            }
            ColumnLayout {
                Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 4
                LabelText { text: libRow.game.title; font.weight: Font.DemiBold; Layout.fillWidth: true; MouseArea { anchors.fill:parent; enabled: !!libRow.game.pcCached; cursorShape:Qt.PointingHandCursor; onClicked:win.openGame(libRow.game) } }
                Caption { text: libRow.game.source; Layout.fillWidth: true }
            }
            LabelText { text: libRow.game.demoSize; font.pixelSize: 13; Layout.preferredWidth: 75; Layout.minimumWidth: 75; Layout.maximumWidth: 75 }
            Item {
                Layout.preferredWidth: 142; Layout.minimumWidth: 142; Layout.maximumWidth: 142; Layout.preferredHeight: 22
                Row { spacing: 6; anchors.verticalCenter: parent.verticalCenter
                    Rectangle { width: 7; height: 7; radius: 4; color: libRow.game.updateAvailable?"#d7ae73":win.accent; anchors.verticalCenter: parent.verticalCenter }
                    Caption { text: libRow.game.pcCached ? "Скачано на ПК" : services.preview ? (libRow.game.updateAvailable?"Доступно обновление":"Установлено") : "Лаунчер найден"; color: libRow.game.updateAvailable?"#d5b989":win.accent; font.pixelSize: 12; anchors.verticalCenter: parent.verticalCenter }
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
                    Layout.fillWidth: true; Layout.preferredHeight: 110
                    Column {
                        anchors.fill: parent; anchors.margins: 12; spacing: 9
                        Row { spacing: 8; Image { source: "icons/wifi-off.svg"; width: 14; height: 14; sourceSize.width: 42; sourceSize.height: 42; anchors.verticalCenter: parent.verticalCenter } Caption { text: services.deviceState==="scanned" ? "Снимок получен" : services.deviceState==="busy" ? "Чтение..." : "Не подключено" } }
                        LabelText { text: services.deviceState==="scanned" ? "Библиотека прочитана" : "Подключить консоль"; font.weight: Font.DemiBold }
                        LinkButton { text: "Настроить"; width: parent.width; onClicked: win.page="device" }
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
                    LabelText { text: win.page==="port" ? (win.selected.title || "Порт") : win.titles[win.page]; font.pixelSize: 15; font.weight: Font.DemiBold; Layout.leftMargin: win.canHideSidebar ? 7 : 0 }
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
                        SmoothTip { visible: downloadHeader.hovered; text: queue.count ? "Загрузки: " + queue.count : "Загрузки" }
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
                        visible: win.page!=="port"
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
                                id: readyToggle
                                objectName: "readyToggle"
                                visible: win.source!=="RomsFun"
                                enabled: win.source!=="RomsFun"
                                text: "Ready to Run"
                                selected: win.readyOnly
                                implicitWidth: 147; implicitHeight: 40
                                hoverEnabled: true
                                contentItem: Row {
                                    spacing: 7
                                    Image { source: readyToggle.selected ? "icons/check-active.svg" : "icons/check.svg"; width: 17; height: 17; sourceSize.width: 68; sourceSize.height: 68; anchors.verticalCenter: parent.verticalCenter; opacity: readyToggle.selected ? 1 : 0.6 }
                                    Text { text: readyToggle.text; color: readyToggle.selected ? win.accent : win.ink; font.pixelSize: 13; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
                                }
                                onClicked: win.changeCatalogView(gridTween.running ? win.pendingGridMode : win.gridMode, !(gridTween.running ? win.pendingReadyOnly : win.readyOnly), gridTween.running ? win.pendingSource : win.source)
                                SmoothTip { visible: readyToggle.hovered; text: "Только порты, готовые к запуску" }
                            }

                        }
                        RowLayout {
                            width: parent.width; spacing: 7
                            LabelText { text: win.query ? "Результаты поиска" : win.source==="RomsFun" ? "Каталог игр" : "Каталог портов"; font.pixelSize: 20; font.weight: Font.Bold }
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
                            Caption { Layout.fillWidth: true; text: (win.returnPage==="steam" ? "Steam Bridge" : "Маркетплейс") + "  /  " + (win.selected.title || "") }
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
                                            Text { text: win.selected.compat || "Не указаны"; width: parent.width; color: win.ink; font.pixelSize: 14; wrapMode: Text.WordWrap }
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
                                                    text: win.selectedInstalling ? "Передача на консоль · "+packages.installPercent+"%" : win.selectedCached ? "Скачано на ПК · проверено" : win.selected.source==="OldBits" ? "Пакеты выдаёт OldBits Hub" : win.selected.source==="RomsFun" ? "ROM-образ, не ARM-порт" : win.selectedJobState==="downloading" ? "Загружается · "+win.selectedJobProgress+"%" : win.selectedJobState==="complete" ? "Пакет проверен и сохранён" : win.selectedJobState==="error" ? "Ошибка загрузки" : win.selectedJobState==="queued" ? "В очереди" : packages.cacheState==="checking" ? "Проверка локальных пакетов..." : !win.selected.downloadable ? "Пакет не предоставлен" : "Загрузка на компьютер"
                                                    color: win.selectedJobState==="downloading" || win.selectedJobState==="complete" ? win.accent : win.selectedJobState==="queued" ? "#d5b989" : win.muted
                                                    Layout.fillWidth: true; font.pixelSize: 12
                                                }
                                            }
                                            TransferTrack { objectName: "portTransferProgress"; visible: win.selectedCached || win.selectedJobIndex>=0; width: parent.width; percent: win.selectedInstalling ? packages.installPercent : win.selectedJobProgress }
                                        }
                                        LinkButton {
                                            id: portQueueButton
                                            objectName: "queueDemoButton"; width: parent.width
                                            text: win.selectedInstalling ? "Отменить передачу" : win.selectedCached ? "Установить на консоль" : win.selected.source==="OldBits" ? "Перейти в OldBits" : win.selected.source==="RomsFun" ? "Подготовить окружение" : win.selectedJobState==="downloading" || win.selectedJobState==="queued" ? "Отменить загрузку" : win.selectedJobState==="error" ? "Повторить загрузку" : win.selectedJobState==="complete" ? "Убрать из списка" : services.preview ? "В очередь" : "Скачать пакет"
                                            enabled: win.selected.source==="RomsFun" ? !packages.installing && !romWorkflow.busy : win.externalProvider(win.selected) ? win.validProviderPage(win.selected) : win.selectedInstalling ? true : win.selectedCached ? win.canInstallIds([win.selected.id]) : services.preview || win.selectedJobIndex>=0 || (!!win.selected.downloadable && packages.cacheState!=="checking")
                                            primary: win.externalProvider(win.selected) ? enabled : win.selectedCached ? enabled : win.selectedJobIndex<0
                                            onClicked: { if(win.selected.source==="RomsFun") { romWorkflow.prepare(win.selected,services.deviceTarget); romSetupDialog.open() } else if(win.externalProvider(win.selected)) win.requestProviderPage(win.selected); else if(win.selectedInstalling) packages.cancelInstall(); else if(win.selectedCached) win.requestInstall([win.selected.id]); else if(win.selectedJobState==="error") { win.cancelJob(win.selected.id); win.queueGame(win.selected, portQueueButton) } else if(win.selectedJobIndex>=0) win.cancelJob(win.selected.id); else win.queueGame(win.selected,portQueueButton) }
                                        }
                                        LinkButton { visible: (win.selected.source==="RomsFun" || !win.externalProvider(win.selected)) && !win.selectedCached && !win.selectedConsoleInstalled; width: parent.width; text: win.selected.source==="OldBits" ? "Страница OldBits" : win.selected.source==="RomsFun" ? "Страница источника" : win.selected.bridge ? "Открыть Steam Bridge" : "Подключить устройство"; onClicked: { if(win.selected.source==="RomsFun" || win.selected.source==="OldBits") win.requestProviderPage(win.selected); else win.page=win.selected.bridge?"steam":"device" } }
                                        LinkButton {
                                            id: portDeleteButton
                                            objectName: "portDeleteButton"
                                            visible: win.selectedCached || win.selectedConsoleInstalled
                                            width: parent.width; text: "Удалить"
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
                                            onClicked: portDeleteMenu.visible ? portDeleteMenu.close() : portDeleteMenu.open()
                                            Popup {
                                                id: portDeleteMenu
                                                objectName: "portDeleteMenu"
                                                parent:portDeleteButton
                                                x:0; y:portDeleteButton.height+5; width:portDeleteButton.width
                                                padding:6; modal:false; focus:true
                                                closePolicy:Popup.CloseOnEscape | Popup.CloseOnPressOutsideParent
                                                background:Panel { color:"#202a36"; radius:10; border.color:"#415363" }
                                                implicitHeight: deleteMenuItems.implicitHeight+12
                                                enter:Transition { NumberAnimation { property:"opacity"; from:0; to:1; duration:150 } }
                                                exit:Transition { NumberAnimation { property:"opacity"; from:1; to:0; duration:110 } }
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
                                                        objectName:"deleteConsoleMenuItem"; width:parent.width; enabled:false; text:"Удалить с консоли"
                                                        contentItem:Row {
                                                            spacing:8
                                                            Image { source:"icons/gamepad-2.svg"; width:16; height:16; opacity:0.6; sourceSize.width:64; sourceSize.height:64; anchors.verticalCenter:parent.verticalCenter }
                                                            Text { text:"Удалить с консоли"; color:win.muted; font.pixelSize:13; anchors.verticalCenter:parent.verticalCenter }
                                                        }
                                                    }
                                                    Caption { text:win.selectedConsoleInstalled?"Состав файлов ещё не проверен":"Порт на консоли не найден"; width:parent.width; font.pixelSize:10; leftPadding:8 }
                                                }
                                            }
                                            Connections { target:win; function onPageChanged(){portDeleteMenu.close()} function onSelectedChanged(){portDeleteMenu.close()} }
                                        }
                                        Caption { text: win.selectedCached ? (services.deviceState==="scanned" ? "Передача через PortMaster" : "Подключите консоль в «Устройства»") : services.preview ? "Демо: реальная загрузка отключена." : win.selected.source==="OldBits" ? ((win.selected.status==="Coming soon" || win.selected.status==="In development") ? "Установка после выпуска через OldBits Hub" : "Установка через OldBits Hub") : win.selected.source==="RomsFun" ? "Подбор среды и перенос локального ROM" : win.selected.downloadable ? "ZIP на ПК · установка отдельно" : "Нет официального пакета для загрузки"; width: parent.width; color: "#e7c182"; font.pixelSize: 11 }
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
                                            model: [{key:"Источник",value:win.selected.source || "—"},{key:"Совместимость",value:win.selected.compat || "Не указана"},{key:"Тип порта",value:win.selected.kind || "—"},{key:"Статус",value:win.sourceStatus(win.selected,false)}]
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
                        visible: win.page==="device"; width: content.inner; spacing: 16
                        Panel {
                            width: parent.width; height: 222
                            RowLayout {
                                anchors.fill: parent; anchors.margins: 22; spacing: 22
                                Rectangle { width: 190; height: 121; radius: 22; color: "#2b3544"; border.color: "#516276"
                                    Rectangle { anchors.centerIn: parent; width: 108; height: 83; radius: 6; color: "#121a20"; border.color: "#374650"; Text { anchors.centerIn: parent; text: "LINK"; color: win.accent; font.weight: Font.Bold; font.letterSpacing: 3; font.pixelSize: 19 } }
                                    Text { anchors.left: parent.left; anchors.leftMargin: 12; anchors.verticalCenter: parent.verticalCenter; text: "+"; color: "#8197ae"; font.pixelSize: 37 }
                                    Text { anchors.right: parent.right; anchors.rightMargin: 12; anchors.verticalCenter: parent.verticalCenter; text: "••"; color: "#8197ae"; font.pixelSize: 22 }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true; spacing: 10
                                    Caption { text: "ПОДКЛЮЧЕНИЕ УСТРОЙСТВА"; color: win.accent; font.letterSpacing: 1.5 }
                                    LabelText { text: services.deviceState==="busy" ? "Чтение библиотеки..." : services.deviceState==="scanned" ? "Библиотека прочитана" : "Нет подключения"; font.pixelSize: 24; font.weight: Font.Bold; Layout.fillWidth: true }
                                    Caption { text: services.deviceState==="scanned" ? services.deviceLabel + " · снимок библиотеки, сеанс закрыт" : "Чтение портов по SFTP (muOS) или с SD-карты. Без записи на консоль."; Layout.fillWidth: true; wrapMode: Text.WordWrap; elide: Text.ElideNone }
                                    RowLayout {
                                        LinkButton { text: "Подключить по Wi-Fi"; primary: true; enabled: services.deviceState!=="busy" && !packages.installing && !romWorkflow.busy; onClicked: wifiDialog.open() }
                                        LinkButton { text: "SD-карта"; enabled: services.deviceState!=="busy" && !packages.installing && !romWorkflow.busy; onClicked: sdDialog.open() }
                                        LinkButton { text: "Сбросить"; visible: services.deviceState==="scanned"; onClicked: services.disconnectDevice() }
                                    }
                                }
                            }
                        }
                        Panel {
                            width: parent.width; height: 130
                            Column { anchors.fill: parent; anchors.margins: 20; spacing: 10
                                LabelText { text: "AnberHub на консоли"; font.pixelSize: 19; font.weight: Font.Bold }
                                Caption { text: "Установка и обновление официального ARM64-пакета"; width: parent.width }
                                LinkButton { text: "Установить / обновить"; enabled: false }
                            }
                        }
                    }
                    Column {
                        id: libraryPage
                        objectName: "libraryPage"
                        visible: win.page==="library"; width: content.inner; spacing: 15
                        property string location: "console"
                        property var selectedIds: []
                        property var games: location==="pc" ? backend.cachedLibrary(packages.cachedIds) : services.preview ? backend.demoLibrary() : services.library
                        function toggleSelection(id) { selectedIds=selectedIds.includes(id)?selectedIds.filter(x=>x!==id):selectedIds.concat([id]) }
                        function selectVisible() {
                            const ids=filtered.map(g=>g.id)
                            const all=ids.length && ids.every(id=>selectedIds.includes(id))
                            selectedIds=all ? selectedIds.filter(id=>!ids.includes(id)) : Array.from(new Set(selectedIds.concat(ids)))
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
                            width: parent.width; height: win.libraryLayout==="classic"?132:94
                            color: "#192632"
                            RowLayout {
                                anchors.fill: parent; anchors.margins: 16; spacing: 14
                                Rectangle {
                                    Layout.preferredWidth: 48; Layout.preferredHeight: 48; radius: 11; color: "#293d49"
                                    Image { anchors.centerIn: parent; source: "icons/gamepad-2.svg"; width: 28; height: 28; sourceSize.width: 96; sourceSize.height: 96 }
                                }
                                ColumnLayout {
                                    Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 5
                                    LabelText { text: libraryPage.location==="pc" ? "Скачанные пакеты" : services.preview ? "Демо-библиотека" : services.deviceState==="scanned" ? "Игры на консоли" : "Консоль не подключена"; font.pixelSize: 20; font.weight: Font.Bold; Layout.fillWidth: true }
                                    Caption { text: libraryPage.location==="pc" ? (packages.cacheState==="checking" ? "Проверяем сохранённые пакеты..." : "ZIP хранятся на ПК. Установка доступна через PortMaster после выбора консоли.") : services.preview ? "Показаны примеры игр" : services.deviceState==="scanned" ? services.deviceLabel+" · найдены локальные лаунчеры; игровые файлы не проверены" : "Подключите консоль или выберите SD-карту."; Layout.fillWidth: true; wrapMode: Text.WordWrap; elide: Text.ElideNone; color: "#d5b989" }
                                }
                                LinkButton { text: services.deviceState==="scanned" ? "Устройства" : "Подключить консоль"; primary: true; onClicked: win.page="device" }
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
                            LinkButton { objectName: "libraryUpdatesFilter"; visible: libraryPage.location==="console"; text: services.preview ? "Обновления · "+libraryPage.updates : "Версии не проверены"; enabled: services.preview; selected: libraryPage.updatesOnly; onClicked: libraryPage.updatesOnly=!libraryPage.updatesOnly }
                            Caption { text: libraryPage.filtered.length+" / "+libraryPage.games.length; color: win.accent }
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
                            visible:libraryPage.location==="pc"
                            width:parent.width; height:64; color:"#182631"
                            RowLayout {
                                anchors.fill:parent; anchors.margins:10; spacing:8
                                LinkButton { objectName:"pcSelectAll"; text:libraryPage.filtered.length && libraryPage.filtered.every(g=>libraryPage.selectedIds.includes(g.id)) ? "Снять выбор" : "Выбрать все"; enabled:libraryPage.filtered.length>0; onClicked:libraryPage.selectVisible() }
                                Caption { text:"Выбрано: "+libraryPage.selectedIds.length; Layout.fillWidth:true; color:win.accent }
                                LinkButton { objectName:"pcBatchInstall"; text:"Установить на консоль"; primary:enabled; enabled:win.canInstallIds(libraryPage.selectedIds); onClicked:win.requestInstall(libraryPage.selectedIds) }
                                LinkButton { text:"Обновить"; enabled:false }
                                LinkButton { objectName:"pcBatchDelete"; text:"Удалить"; enabled:libraryPage.selectedIds.length>0 && !packages.cacheBusy && !packages.installing; onClicked:win.requestDelete(libraryPage.selectedIds) }
                            }
                        }
                        Panel {
                            visible: libraryPage.location==="pc" && packages.installing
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
                                            Item { visible:libraryPage.location==="pc"; Layout.preferredWidth:22 } Caption { text: "ИГРА"; Layout.fillWidth: true; font.letterSpacing: 0.8 }
                                            Caption { text: "РАЗМЕР"; Layout.preferredWidth: 75; Layout.minimumWidth: 75; Layout.maximumWidth: 75; font.letterSpacing: 0.6 }
                                            Caption { text: "СОСТОЯНИЕ"; Layout.preferredWidth: 142; Layout.minimumWidth: 142; Layout.maximumWidth: 142; font.letterSpacing: 0.6 }
                                            Item { Layout.preferredWidth: 119; Layout.minimumWidth: 119; Layout.maximumWidth: 119 }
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
                                                Rectangle {
                                                    anchors.right: parent.right; anchors.top: parent.top; anchors.margins: 7; radius: 5
                                                    color: libCard.modelData.updateAvailable?"#493c2d":"#203f38"; height: 24; width: cardStatus.implicitWidth+14
                                                    Text { id: cardStatus; anchors.centerIn: parent; text: services.preview ? (libCard.modelData.updateAvailable?"Обновление":"Установлено") : "Лаунчер найден"; font.pixelSize: 11; color: libCard.modelData.updateAvailable?"#e7c182":win.accent }
                                                }
                                            }
                                            LabelText { text: libCard.modelData.title; font.weight: Font.DemiBold; font.pixelSize: 15; width: parent.width }
                                            RowLayout { width: parent.width; Caption { text: libCard.modelData.source; Layout.fillWidth: true } Caption { text: libCard.modelData.demoSize } }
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
                        id: bridgePage
                        objectName: "bridgePage"
                        visible: win.page==="steam"; width: content.inner; spacing: 14
                        property var recipes: backend.recipes()
                        function scanDemo() { services.scanBridge() }
                        Column {
                            objectName: "bridgeClassic"
                            visible: win.bridgeLayout==="classic"; width: parent.width; spacing: 14
                        Panel { width: parent.width; height: 142
                            Column { anchors.fill: parent; anchors.margins: 20; spacing: 9
                                LabelText { text: "Steam Bridge"; font.pixelSize: 23; font.weight: Font.Bold }
                                Caption { text: "Семь поддерживаемых рецептов из существующего Link. Рецепты — не подтверждение владения играми."; width: parent.width; wrapMode: Text.WordWrap; elide: Text.ElideNone }
                                LinkButton { text: "Найти установленные игры"; primary: true; onClicked: win.demoMessage("Поиск по Steam и GOG будет подключён к проверенному Python-ядру. Этот прототип не читает аккаунты.") }
                            }
                        }
                        Repeater {
                            model: bridgePage.recipes
                            delegate: Panel {
                                required property var modelData
                                required property int index
                                width: content.inner; height: 73
                                RowLayout { anchors.fill: parent; anchors.margins: 10; spacing: 12
                                    Image { Layout.preferredWidth: 82; Layout.preferredHeight: 48; source: modelData.art; fillMode: Image.PreserveAspectFit }
                                    ColumnLayout { Layout.fillWidth: true; LabelText { text: modelData.title; font.weight: Font.DemiBold; Layout.fillWidth: true } Caption { text: "Рецепт переноса оригинальных файлов" } }
                                    LinkButton { objectName: "bridgeDetailClassic_"+index; text: "Подробнее"; onClicked: win.openGame(modelData) }
                                }
                            }
                        }
                        }
                        Column {
                            objectName: "bridgeLibrary"
                            visible: win.bridgeLayout==="library"; width: parent.width; spacing: 16
                            Panel {
                                width: parent.width; height: localSourceBody.implicitHeight+32; color: "#192632"
                                Column {
                                    id: localSourceBody
                                    anchors.fill: parent; anchors.margins: 16; spacing: 11
                                    RowLayout {
                                        width: parent.width; spacing: 10
                                        ColumnLayout {
                                            Layout.fillWidth: true; spacing: 5
                                            LabelText { text: "Локальные источники"; font.pixelSize: 20; font.weight: Font.Bold; Layout.fillWidth: true }
                                            Caption { text: "Проверка установленных игр на этом компьютере"; Layout.fillWidth: true; wrapMode: Text.WordWrap; elide: Text.ElideNone }
                                        }
                                        LinkButton { objectName: "bridgeScanLibrary"; text: services.bridgeState==="busy" ? "Поиск..." : "Найти игры"; primary: true; enabled: services.bridgeState!=="busy"; onClicked: bridgePage.scanDemo() }
                                    }
                                    RowLayout {
                                        width: parent.width; spacing: 12
                                        Repeater {
                                            model: ["Steam","GOG"]
                                            delegate: Rectangle {
                                                required property string modelData
                                                Layout.fillWidth: true; Layout.preferredHeight: 55; radius: 9
                                                color: "#202d39"; border.color: "#34444e"
                                                RowLayout { anchors.fill: parent; anchors.margins: 12; spacing: 10
                                                    Image { source: "icons/hard-drive.svg"; Layout.preferredWidth: 22; Layout.preferredHeight: 22; sourceSize.width: 64; sourceSize.height: 64 }
                                                    LabelText { text: modelData; font.weight: Font.DemiBold; Layout.fillWidth: true }
                                                    Caption { text: services.bridgeState==="busy" ? "Поиск..." : services.bridgeState==="complete" ? Object.values(services.bridgeMatches).filter(m=>m.some(x=>x.store===modelData)).length+" найдено" : services.bridgeState==="error" ? "Ошибка" : "Не проверено"; color: services.bridgeState==="complete" ? win.accent : "#d5b989" }
                                                }
                                            }
                                        }
                                    }
                                    Caption { text: "Только локальные метаданные; вход в Steam/GOG не требуется"; color: win.muted }
                                }
                            }
                            RowLayout {
                                width: parent.width
                                LabelText { text: "Совместимые порты"; font.pixelSize: 20; font.weight: Font.Bold; Layout.fillWidth: true }
                                Caption { text: bridgePage.recipes.length + " рецептов"; color: win.accent }
                            }
                            Panel {
                                width: parent.width; height: compatibleList.implicitHeight+20; color: "#182631"
                                Column {
                                    id: compatibleList
                                    x: 10; y: 10; width: parent.width-20; spacing: 0
                                    Repeater {
                                        model: bridgePage.recipes
                                        delegate: Rectangle {
                                            id: compatibleRow
                                            required property var modelData
                                            required property int index
                                            width: parent.width; height: 62; radius: 8; color: "#182631"
                                            HoverHandler { id: bridgeRowHover; acceptedDevices: PointerDevice.Mouse; blocking: false }
                                            Rectangle { anchors.fill: parent; radius: parent.radius; color: "#20323c"; opacity: bridgeRowHover.hovered?1:0; Behavior on opacity { NumberAnimation { duration: 180 } } }
                                            RowLayout {
                                                anchors.fill: parent; anchors.margins: 9; spacing: 12
                                                Rectangle {
                                                    Layout.preferredWidth: 90; Layout.preferredHeight: 44; radius: 6; color: compatibleRow.modelData.color; clip: true
                                                    ArtworkFrame { anchors.fill: parent; artwork: compatibleRow.modelData.art; gameTitle: compatibleRow.modelData.title; portraitHint: win.portraitSource(compatibleRow.modelData.source) }
                                                }
                                                ColumnLayout {
                                                    Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 3
                                                    LabelText { text: compatibleRow.modelData.title; font.weight: Font.DemiBold; Layout.fillWidth: true }
                                                    Caption { text: "Оригинал: "+compatibleRow.modelData.originalTitle; Layout.fillWidth: true }
                                                }
                                                Caption { text: services.bridgeState==="complete" ? ((services.bridgeMatches[compatibleRow.modelData.id] || []).map(x=>x.store).join(" / ") || "Не найдено") : services.bridgeState==="busy" ? "Поиск..." : "Источник не проверен"; color: (services.bridgeMatches[compatibleRow.modelData.id] || []).length ? win.accent : "#d5b989" }
                                                LinkButton { objectName: "bridgeDetailLibrary_"+compatibleRow.index; text: "Подробнее"; onClicked: win.openGame(compatibleRow.modelData) }
                                            }
                                            Rectangle { visible: compatibleRow.index<bridgePage.recipes.length-1; x: 9; width: parent.width-18; height: 1; color: "#2c3d48"; anchors.bottom: parent.bottom }
                                        }
                                    }
                                }
                            }
                        }
                        Column {
                            objectName: "bridgeGuided"
                            visible: win.bridgeLayout==="guided"; width: parent.width; spacing: 14
                            Panel {
                                width: parent.width; height: 184; color: "#192632"
                                Column {
                                    anchors.fill: parent; anchors.margins: 16; spacing: 11
                                    LabelText { text: "Перенос оригинальных файлов"; font.pixelSize: 20; font.weight: Font.Bold; width: parent.width }
                                    RowLayout {
                                        width: parent.width; spacing: 12
                                        Repeater {
                                            model: [{n:"01",title:"Найти игры",note:"Steam / GOG на ПК"},{n:"02",title:"Выбрать порт",note:"Проверить файлы"},{n:"03",title:"Передать",note:"На подключённую консоль"}]
                                            delegate: Rectangle {
                                                required property var modelData
                                                Layout.fillWidth: true; Layout.minimumWidth: 0; Layout.preferredHeight: 64; radius: 8; color: "#202d39"; border.color: "#34444e"
                                                RowLayout {
                                                    anchors.fill: parent; anchors.margins: 9; spacing: 9
                                                    Rectangle {
                                                        Layout.preferredWidth: 30; Layout.preferredHeight: 30; radius: 8; color: "#294842"
                                                        Text { anchors.centerIn: parent; text: modelData.n; font.pixelSize: 13; font.weight: Font.Bold; color: win.accent }
                                                    }
                                                    ColumnLayout {
                                                        Layout.fillWidth: true; Layout.minimumWidth: 0; spacing: 3
                                                        LabelText { text: modelData.title; font.weight: Font.DemiBold; Layout.fillWidth: true }
                                                        Caption { text: modelData.note; Layout.fillWidth: true }
                                                    }
                                                }
                                            }
                                        }
                                    }
                                    RowLayout {
                                        width: parent.width; spacing: 12
                                        LinkButton { objectName: "bridgeScanGuided"; text: "Найти установленные игры"; primary: true; onClicked: bridgePage.scanDemo() }
                                        Caption { text: "Демо · ПК не проверен"; color: "#d5b989"; Layout.fillWidth: true }
                                    }
                                }
                            }
                            RowLayout {
                                width: parent.width
                                LabelText { text: "Поддерживаемые порты"; font.pixelSize: 20; font.weight: Font.Bold; Layout.fillWidth: true }
                                Caption { text: bridgePage.recipes.length+" рецептов"; color: win.accent }
                            }
                            Grid {
                                id: guideGrid
                                width: parent.width; columns: width>=850?4:3; columnSpacing: 12; rowSpacing: 12
                                Repeater {
                                    model: bridgePage.recipes
                                    delegate: Panel {
                                        id: bridgeCard
                                        required property var modelData
                                        required property int index
                                        objectName: "bridgeDetailGuided_"+index
                                        width: (guideGrid.width-(guideGrid.columns-1)*guideGrid.columnSpacing)/guideGrid.columns
                                        height: bridgeCardBody.implicitHeight+16; radius: 12
                                        color: cardBridgeMouse.containsMouse ? "#223640" : "#182631"
                                        border.color: cardBridgeMouse.containsMouse ? "#548d80" : win.border
                                        Behavior on color { ColorAnimation { duration: 180 } }
                                        Behavior on border.color { ColorAnimation { duration: 180 } }
                                        Column {
                                            id: bridgeCardBody
                                            x: 8; y: 8; width: parent.width-16; spacing: 7
                                            Rectangle {
                                                width: parent.width; height: 86; radius: 7; color: bridgeCard.modelData.color; clip: true
                                                ArtworkFrame { anchors.fill: parent; artwork: bridgeCard.modelData.art; gameTitle: bridgeCard.modelData.title; portraitHint: win.portraitSource(bridgeCard.modelData.source) }
                                            }
                                            LabelText { text: bridgeCard.modelData.title; width: parent.width; font.weight: Font.DemiBold }
                                            Caption { text: "Оригинал: "+bridgeCard.modelData.originalTitle; width: parent.width }
                                            Caption { text: "Не проверено"; width: parent.width; color: "#d5b989"; font.pixelSize: 11 }
                                        }
                                        MouseArea { id: cardBridgeMouse; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: win.openGame(bridgeCard.modelData) }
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
    Dialog {
        id: wifiDialog
        title: "Подключение к muOS (SFTP)"
        parent: Overlay.overlay
        anchors.centerIn: parent
        width: 430
        modal: true
        standardButtons: Dialog.Cancel
        background: Panel { color: "#202a36" }
        contentItem: ColumnLayout {
            spacing: 10
            Caption { text: "Введите адрес консоли в локальной сети. Link пока только читает список портов."; wrapMode: Text.WordWrap; Layout.fillWidth: true; elide: Text.ElideNone }
            TextField { id: wifiHost; placeholderText: "IP / hostname"; Layout.fillWidth: true; selectByMouse: true }
            SpinBox { id: wifiPort; from: 1; to: 65535; value: 2022; editable: true; Layout.fillWidth: true }
            TextField { id: wifiPassword; placeholderText: "Пароль SFTP (muos)"; echoMode: TextInput.Password; Layout.fillWidth: true }
            ComboBox { id: wifiStorage; model: ["Primary Storage", "Secondary Storage", "External Storage"]; Layout.fillWidth: true }
            LinkButton {
                text: "Прочитать библиотеку"; primary: true
                enabled: wifiHost.text.trim().length>0 && wifiPassword.text.length>0
                Layout.fillWidth: true
                onClicked: {
                    services.scanWiFi(wifiHost.text, wifiPort.value, wifiPassword.text, wifiStorage.currentText)
                    wifiPassword.clear()
                    wifiDialog.close()
                }
            }
        }
        onRejected: wifiPassword.clear()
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
        parent:Overlay.overlay; anchors.centerIn:parent; width:560; modal:true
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
                    LabelText { text:"Окружение ROM"; font.pixelSize:21; font.weight:Font.Bold; Layout.fillWidth:true }
                    Caption { text:romWorkflow.gameTitle; Layout.fillWidth:true }
                }
            }
            Panel {
                visible:!!romWorkflow.spec.id
                Layout.fillWidth:true; Layout.preferredHeight:romSpecBody.implicitHeight+24
                color:"#202d39"; radius:10
                Column {
                    id:romSpecBody; x:12; y:12; width:parent.width-24; spacing:8
                    LabelText { text:romWorkflow.spec.name || ""; font.pixelSize:17; font.weight:Font.Bold; width:parent.width }
                    Caption {
                        visible:!!romWorkflow.environment.firmware
                        text:"Прошивка: "+(romWorkflow.environment.firmware==="muos_alias" ? "muOS · SFTP-раздел" : romWorkflow.environment.firmware==="muos_layout" ? "muOS · структура SD" : "не подтверждена")
                        width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone
                    }
                    Caption { text:"Эмулятор / ядро"; color:win.accent }
                    Text { text:romWorkflow.spec.emulator_hint || ""; color:win.ink; width:parent.width; font.pixelSize:14; wrapMode:Text.WordWrap; textFormat:Text.PlainText }
                    Caption { text:(romWorkflow.spec.core || "")+(romWorkflow.environment.core_state ? " · "+win.coreLabel(romWorkflow.environment.core_state) : " · проверка на устройстве"); width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                    Caption { text:"ROM-папка"; color:win.accent }
                    Text { text:romWorkflow.environment.rom_directory || ("roms/"+((romWorkflow.spec.folder_candidates || [])[0] || "—")); width:parent.width; color:win.ink; font.pixelSize:13; wrapMode:Text.WrapAnywhere; textFormat:Text.PlainText }
                    Caption {
                        visible:!!romWorkflow.environment.emulator_state
                        text:"RetroArch: "+win.coreLabel(romWorkflow.environment.emulator_state || "unknown")
                        width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone
                    }
                    Caption {
                        text:"BIOS: "+((romWorkflow.spec.bios_names || []).length ? romWorkflow.spec.bios_names.join(", ")+" · "+win.biosLabel(romWorkflow.environment.bios_state || "unknown") : "отдельные файлы в профиле не указаны")
                        width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone
                    }
                    Caption { visible:romWorkflow.spec.id==="gba"; text:"mGBA может запускать GBA без отдельного BIOS."; width:parent.width; wrapMode:Text.WordWrap; elide:Text.ElideNone }
                    LinkButton {
                        visible: (romWorkflow.environment.firmware==="muos_alias" || romWorkflow.environment.firmware==="muos_layout") && romWorkflow.environment.core_state!=="present"
                        text:"Как установить ядро в muOS"; implicitHeight:30; font.pixelSize:11
                        onClicked:Qt.openUrlExternally("https://muos.dev/systems/cores")
                    }
                }
            }
            Text {
                visible:!romWorkflow.spec.id; Layout.fillWidth:true; color:"#d5b989"; wrapMode:Text.WordWrap; font.pixelSize:14
                text:"Для этой платформы ещё нет проверенного профиля переноса Link. Нельзя автоматически установить несовместимое ядро или образ на RG40XX H."
            }
            Caption { visible:!!romWorkflow.spec.id; text:romWorkflow.target.kind ? "Устройство: "+services.deviceLabel : "Сначала подключите консоль или выберите SD-карту в «Устройства»."; Layout.fillWidth:true; wrapMode:Text.WordWrap; elide:Text.ElideNone }
            RowLayout {
                visible:!!romWorkflow.spec.id
                Layout.fillWidth:true; spacing:8
                LinkButton { objectName:"romSelectFile"; text:"Выбрать ROM с ПК"; enabled:!romWorkflow.busy; onClicked:romFileDialog.open() }
                ColumnLayout {
                    Layout.fillWidth:true; Layout.minimumWidth:0; spacing:3
                    LabelText { text:romWorkflow.filename || "Файл не выбран"; Layout.fillWidth:true; font.pixelSize:13 }
                    Caption { text:romWorkflow.fileSize; visible:!!romWorkflow.filename }
                }
            }
            Text { visible:!!romWorkflow.spec.id; text:"Link переносит выбранный вами законно полученный ROM в папку системы и проверяет копию. Ядра и BIOS не скачиваются вслепую: если окружение не подтверждено, будет показано, что ещё нужно проверить."; color:win.muted; Layout.fillWidth:true; wrapMode:Text.WordWrap; font.pixelSize:12 }
            Text { visible:!!romWorkflow.message; text:romWorkflow.message+(romWorkflow.destination ? " · "+romWorkflow.destination : ""); color:romWorkflow.destination?win.accent:win.muted; Layout.fillWidth:true; wrapMode:Text.WrapAnywhere; textFormat:Text.PlainText; font.pixelSize:13 }
            TransferTrack { visible:romWorkflow.mode==="transfer" || !!romWorkflow.destination; Layout.fillWidth:true; percent:romWorkflow.percent }
            Rectangle { Layout.fillWidth:true; Layout.preferredHeight:1; color:win.border }
            RowLayout {
                Layout.fillWidth:true; spacing:8
                LinkButton { text:romWorkflow.busy?"Отменить":"Закрыть"; onClicked:romWorkflow.busy?romWorkflow.cancel():romSetupDialog.close() }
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
                    objectName:"romInstallButton"; text:"Установить на консоль"; primary:enabled
                    visible:!!romWorkflow.spec.id
                    enabled:!!romWorkflow.filename && !!romWorkflow.target.kind && !romWorkflow.busy && !packages.installing && !romWorkflow.destination
                    onClicked:{
                        if(romWorkflow.target.kind==="sd")romWorkflow.transferSD()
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
            TextField { id:romPassword; placeholderText:"Пароль SFTP (muos)"; echoMode:TextInput.Password; Layout.fillWidth:true }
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
    Dialog {
        id: installConfirm
        objectName:"installConfirm"
        property var ids:[]
        property var target:({})
        property string destination:""
        title:"Передать пакеты на консоль?"
        parent:Overlay.overlay; anchors.centerIn:parent; width:500; modal:true
        standardButtons:Dialog.Ok|Dialog.Cancel
        background:Panel { color:"#202a36" }
        contentItem:Text { text:"Пакетов: "+installConfirm.ids.length+"\nУстройство: "+installConfirm.destination+"\n\nZIP будут проверены и переданы в папку autoinstall. PortMaster завершит установку на консоли."; color:win.ink; wrapMode:Text.WordWrap; font.pixelSize:14 }
        onAccepted: {
            if(target.kind==="sd") packages.stageSD(ids,target.path)
            else if(target.kind==="wifi") installPasswordDialog.open()
        }
    }
    Dialog {
        id: installPasswordDialog
        title:"Подключение для передачи (SFTP)"
        parent:Overlay.overlay; anchors.centerIn:parent; width:430; modal:true
        standardButtons:Dialog.Cancel
        background:Panel { color:"#202a36" }
        contentItem:ColumnLayout {
            Caption { text:installConfirm.destination; Layout.fillWidth:true }
            TextField { id:installPassword; placeholderText:"Пароль SFTP (muos)"; echoMode:TextInput.Password; Layout.fillWidth:true }
            LinkButton { text:"Передать пакеты"; primary:true; enabled:installPassword.text.length>0; Layout.fillWidth:true; onClicked:{ packages.stageWiFi(installConfirm.ids,installConfirm.target.host,installConfirm.target.port,installPassword.text,installConfirm.target.storage); installPassword.clear(); installPasswordDialog.close() } }
        }
        onRejected:installPassword.clear()
    }
    Dialog {
        id: fingerprintDialog
        property bool installRequest:false
        property bool romRequest:false
        property string deviceAddress: ""
        property string fingerprint: ""
        title: "Проверка ключа устройства"
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        width: 500
        closePolicy: Popup.NoAutoClose
        standardButtons: Dialog.Ok | Dialog.Cancel
        background: Panel { color: "#202a36" }
        contentItem: ColumnLayout {
            spacing: 12
            Text { text: "Сверьте отпечаток ключа SFTP со своим устройством ("+fingerprintDialog.deviceAddress+"). Подтвердите только если он совпадает."; color: win.ink; wrapMode: Text.WordWrap; Layout.fillWidth: true }
            TextArea { text: fingerprintDialog.fingerprint; readOnly: true; wrapMode: TextEdit.WrapAnywhere; Layout.fillWidth: true; color: win.accent }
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
    Dialog {
        id: notice
        objectName: "mainNotice"
        property alias text: noticeText.text
        parent: Overlay.overlay
        anchors.centerIn: parent
        modal: true
        padding: 20
        width: 420
        background: Panel { color: "#202a36" }
        contentItem: Column { spacing: 15; Text { id: noticeText; width: parent.width; color: win.ink; wrapMode: Text.WordWrap; font.pixelSize: 14 } LinkButton { text: "OK"; primary: true; onClicked: notice.close() } }
    }
}
