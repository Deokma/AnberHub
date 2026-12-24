"""AnberHub Link: copy your own installed game data to a paired muOS handheld."""
import json
import os
import queue
import re
import stat
import tempfile
import sys
import threading
import time
import tkinter as tk
from contextlib import suppress
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

import link_core as core
import link_mailbox
from aero import Aero
from transfer_view import TransferView
from nxe import Dashboard


def mib(byte_count):
    return f'{byte_count / (1024 * 1024):.1f} МиБ'


def activity_text(text):
    for prefix, label in (('Checking ', 'Проверяю: '), ('Sending ', 'Отправляю: '),
                          ('Verified ', 'Проверено: '), ('Recovered: ', 'Восстановлено: '),
                          ('Already present: ', 'Уже на консоли: ')):
        if text.startswith(prefix):
            return label + text[len(prefix):]
    return text


def default_id():
    recipe = core.DEFAULT_RECIPE
    return getattr(recipe, 'catalog_id', recipe)


class Session:
    """One explicit desktop action, one worker and at most one authenticated session."""
    def __init__(self, cancel, emit, ask, handled):
        self.cancel = cancel
        self.emit = emit
        self.ask = ask
        self.last_update = 0.0
        self.handled = handled

    def check(self):
        if self.cancel.is_set():
            raise InterruptedError('Остановлено.')

    def confirm(self, kind, *args):
        self.check()
        answer = self.ask(kind, *args)
        self.check()
        return answer

    def note(self, text):
        self.emit('status', text)

    def throttled(self, kind, *args, force=False):
        now = time.monotonic()
        if force or now - self.last_update >= 0.12:
            self.last_update = now
            self.emit(kind, *args)

    def source_for(self, recipe, known):
        src = known.get(recipe.catalog_id, '').strip()
        if src:
            return src
        self.note(f'Ищу {recipe.title} в установленных играх Steam и GOG…')
        hits = core.discover(recipe)
        self.check()
        if hits:
            src = str(hits[0][1])
        else:
            src = self.confirm('browse', recipe.title)
            if not src:
                raise InterruptedError('Папка не выбрана. Передача не началась.')
        self.emit('source', recipe.catalog_id, src)
        return src

    def run(self, action, recipe_id, known, host, port, password, storage):
        transport = client = req = None
        uploaded = False
        plan_bytes = done_bytes = 0
        # The helpers below run only in the worker; SFTP is never shared between threads.
        def current():
            return req is None or link_mailbox.same_request(client, req)

        def post(state, done=0, total=0):
            if req is not None:
                if not current():
                    raise InterruptedError('Запрос на консоли изменился или был отозван.')
                link_mailbox.write_status(client, req, state, done, total)

        def approve(addr, fp):
            return bool(self.confirm('fingerprint', addr, port, fp))

        try:
            recipe = core.RECIPES[recipe_id]
            if action == 'find':
                hits = core.discover(recipe)
                self.check()
                if not hits:
                    self.note('Установку не нашёл. Нажми «Папка…» и выбери папку с файлами игры.')
                else:
                    origin, path = hits[0]
                    self.emit('source', recipe_id, str(path))
                    self.note(f'Найдено в {origin}: {path}')
                return

            if action == 'wait':
                self.note('Подключение по SFTP…')
                transport, client = core.connect(host, port, password, approve)
                password = None
                self.note('Консоль подключена. Открой карточку игры в AnberHub и запроси файлы с ПК.')
                while True:
                    self.check()
                    req = link_mailbox.find_request(client, storage)
                    if req is not None:
                        key = (host.casefold(), port, req.base, req.nonce)
                        if key not in self.handled:
                            previous = link_mailbox.read_status(client, req)
                            self.handled.add(key)
                            if previous is None or previous[0] not in ('complete', 'error', 'cancelled'):
                                break
                            self.note('Старый запрос уже закрыт. Создай новый запрос в карточке игры на консоли.')
                        req = None
                    self.cancel.wait(1.0)
                if req.catalog_id not in core.RECIPES:
                    raise ValueError('У этой версии Link нет рецепта для запрошенной игры.')
                recipe = core.RECIPES[req.catalog_id]
                post('awaiting')
                if not self.confirm('request', recipe.title, host, storage):
                    raise InterruptedError('Запрос отклонён. Файлы не отправлены.')
                self.emit('recipe', recipe.catalog_id)
                if not current():
                    raise InterruptedError('Запрос на консоли уже изменился.')

            src = self.source_for(recipe, known)
            self.note('Проверяю файлы игры и считаю контрольные суммы…')
            items = core.prepare(src, self.cancel.is_set,
                                 lambda m: self.throttled('status', activity_text(m)), recipe=recipe)
            self.check()
            plan_bytes = sum(x.size for x in items)
            self.emit('plan', recipe.catalog_id, src, [(item.name,item.size) for item in items])
            if not items:
                raise ValueError('Не нашёл файлов для передачи.')
            if action == 'check':
                self.note(f'{recipe.title}: проверено файлов: {len(items)}, {mib(plan_bytes)}. На консоль ничего не отправлено.')
                return

            if client is None:
                self.note('Подключение по SFTP…')
                transport, client = core.connect(host, port, password, approve)
                password = None
            self.check()
            if not current():
                raise InterruptedError('Запрос на консоли уже изменился.')
            destination = core.device_folder(client,storage,recipe=recipe)
            self.emit('destination',recipe.catalog_id,destination)
            if not self.confirm('transfer', recipe.title, src, host, port, storage, len(items), plan_bytes, destination):
                raise InterruptedError('Передача отменена. Файлы не отправлены.')
            post('working', 0, plan_bytes)
            last_mailbox = last_probe = time.monotonic()

            def interrupted():
                nonlocal last_probe
                if self.cancel.is_set():
                    return True
                now = time.monotonic()
                if req is not None and now - last_probe >= 1.0:
                    last_probe = now
                    if not current():
                        raise InterruptedError('Запрос на консоли изменился. Передача остановлена.')
                return False

            def progress(n, total, msg):
                nonlocal done_bytes, last_mailbox
                done_bytes = int(n)
                self.throttled('progress', n, total, activity_text(msg))
                now = time.monotonic()
                if req is not None and now - last_mailbox >= 1.5:
                    post('working', done_bytes, total)
                    last_mailbox = now

            dest = core.transfer(client, storage, items, interrupted, progress, recipe=recipe)
            uploaded = True
            self.emit('destination',recipe.catalog_id,dest)
            post('complete', plan_bytes, plan_bytes)
            self.emit('complete', f'{recipe.title}: передано или уже совпадало файлов: {len(items)}. Проверено: {mib(plan_bytes)}. Папка: {dest}')
        except Exception as exc:
            cancelled = isinstance(exc, InterruptedError) or self.cancel.is_set()
            if req is not None and not uploaded:
                with suppress(Exception):
                    post('cancelled' if cancelled else 'error', done_bytes, plan_bytes)
            if uploaded:
                self.emit('error', 'Файлы проверены на консоли, но подтвердить завершение запроса не удалось: ' + str(exc))
            elif cancelled:
                self.note('Остановлено. Подключение закрывается.' if self.cancel.is_set() else str(exc))
            else:
                self.emit('error', str(exc) or type(exc).__name__)
        finally:
            password = None
            if client is not None:
                with suppress(Exception):
                    client.close()
            if transport is not None:
                with suppress(Exception):
                    transport.close()


class PairStore:
    """One optional device pin; no accounts, passwords, source paths or recent files."""
    fields = frozenset(('host', 'port', 'storage', 'fingerprint'))

    def __init__(self, path):
        self.path = Path(path)

    @classmethod
    def standard(cls):
        base = os.environ.get('LOCALAPPDATA') if os.name == 'nt' else (
            os.environ.get('XDG_STATE_HOME') or str(Path.home() / '.local' / 'state'))
        return cls(Path(base) / 'AnberHubLink' / 'settings.json') if base else None

    @staticmethod
    def checked(path, directory=False):
        try:
            info = path.lstat()
        except FileNotFoundError:
            return False
        expect = stat.S_ISDIR if directory else stat.S_ISREG
        if not expect(info.st_mode) or (getattr(info, 'st_file_attributes', 0) & 0x400):
            raise ValueError('Небезопасный путь к настройкам Link.')
        return True

    @classmethod
    def validate(cls, value):
        if not isinstance(value, dict) or set(value) != cls.fields:
            raise ValueError('Неверные поля профиля Link.')
        h, p, k = value['host'], value['port'], value['fingerprint']
        if (not isinstance(h, str) or not re.fullmatch(r'[A-Za-z0-9.-]{1,253}', h) or not h.strip('.')
                or type(p) is not int or not 1 <= p <= 65535
                or value['storage'] not in core.STORAGE or not isinstance(k, str)
                or re.fullmatch(r'SHA256:[A-Za-z0-9+/]{43}', k) is None):
            raise ValueError('Неверный профиль или отпечаток ключа Link.')
        return {**value, 'host': h.lower().rstrip('.')}

    def load(self):
        if not self.checked(self.path.parent, directory=True) or not self.checked(self.path):
            return None
        with self.path.open('rb') as f:
            data = f.read(2049)
        if len(data) > 2048:
            raise ValueError('Слишком большой файл настроек Link.')
        def unique(pairs):
            obj = dict(pairs)
            if len(obj) != len(pairs):
                raise ValueError('Повторяющиеся поля профиля Link.')
            return obj
        return self.validate(json.loads(data.decode('utf-8'), object_pairs_hook=unique))

    def save(self, profile):
        value = self.validate(profile)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.checked(self.path.parent, directory=True)
        self.checked(self.path)
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=self.path.parent,
                                             prefix='.pair-', delete=False) as f:
                tmp = Path(f.name)
                json.dump(value, f)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        finally:
            if tmp is not None:
                with suppress(FileNotFoundError):
                    tmp.unlink()

    def forget(self):
        if self.checked(self.path.parent, directory=True) and self.checked(self.path):
            self.path.unlink()


_DEFAULT_STORE = object()


class App:
    def __init__(self, root, profile_store=_DEFAULT_STORE):
        self.root = root
        self.store = PairStore.standard() if profile_store is _DEFAULT_STORE else profile_store
        self.pair = None
        self.pair_error = ''
        root.title('AnberHub Link')
        root.geometry('1260x720')
        root.minsize(1120, 660)
        self.events = queue.Queue()
        self.cancel = threading.Event()
        self.busy = self.closing = False
        self.sources = {}
        self.library_scanning=False
        self.library_state={}
        self.library_hits={}
        self.library_filter="all"
        self.user_selected=False
        self.auto_scan=profile_store is _DEFAULT_STORE
        self.handled = set()
        self.ids = tuple(core.RECIPES)
        self.active_id = default_id()
        self.source = tk.StringVar()
        self.host = tk.StringVar(value='muos.local')
        self.port = tk.StringVar(value='2022')
        self.password = tk.StringVar()
        self.standard_password = tk.BooleanVar(value=True)
        self.storage = tk.StringVar(value=core.STORAGE[0])
        self.status = tk.StringVar(value='Готово! Подключи консоль и нажми «Начать установку».')
        self.remember = tk.BooleanVar(value=False)
        if self.store:
            try:
                self.pair = self.store.load()
            except (OSError, ValueError, RecursionError) as exc:
                self.pair_error = str(exc)
                self.status.set('Нельзя прочитать привязку. Перед подключением исправь файл настроек или нажми «Забыть привязку».')
            if self.pair:
                self.host.set(self.pair['host'])
                self.port.set(str(self.pair['port']))
                self.storage.set(self.pair['storage'])
                self.remember.set(True)
                self.status.set('Сохранённая консоль: ' + self.pair['host'] + '. Введи пароль SFTP, чтобы подключиться.')
        self.widgets = []
        self._layout()
        self.root.update_idletasks()
        self.root.minsize(max(1120,self.root.winfo_reqwidth()),max(660,self.root.winfo_reqheight()))
        self.root.geometry(f"{max(1260,self.root.winfo_reqwidth())}x{max(720,self.root.winfo_reqheight())}")
        self.switch_recipe(self.active_id)
        self.source.trace_add('write',lambda *_:self.transfer_view.set_source(self.source.get()))
        self.host.trace_add('write',lambda *_:self.transfer_view.set_device(self.host.get(),self.storage.get()))
        self.storage.trace_add('write',lambda *_:self.transfer_view.set_device(self.host.get(),self.storage.get()))
        self.transfer_view.set_device(self.host.get(),self.storage.get())
        root.protocol('WM_DELETE_WINDOW', self.close)
        self.set_busy(False)
        self.after = root.after(60, self.poll)
        if self.auto_scan:root.after(300,self.scan_library)

    def control(self, widget, active='normal'):
        self.widgets.append((widget, active))
        return widget

    def _layout(self):
        self.aero=Aero(self.root)
        self.aero.header(self.root).pack(fill='x')
        frame=ttk.Frame(self.root,padding=(18,10));frame.pack(fill='both',expand=True)
        self.dashboard=Dashboard(frame,self.aero)
        # Persistent status area stays available even when browsing other screens.
        home=self.dashboard.pages['home'];library=self.dashboard.pages['library'];transfer=self.dashboard.pages['transfer'];settings=self.dashboard.pages['settings']
        ttk.Label(settings,text='Настройки',style='Page.TLabel').pack(anchor='w',pady=(0,12))
        settings_body=ttk.Frame(settings);settings_body.pack(fill='both',expand=True)
        dev_border,device=self.aero.panel(settings_body,(18,15));dev_border.pack(side='left',fill='both',expand=True,padx=(0,12))
        device.columnconfigure(1,weight=1)
        ttk.Label(device,text='Подключение к Anbernic',style='Section.TLabel').grid(row=0,column=0,columnspan=3,sticky='w')
        ttk.Label(device,text='Одна домашняя Wi-Fi сеть. Стандартные настройки muOS уже выбраны.',style='Muted.TLabel',wraplength=390,justify='left').grid(row=1,column=0,columnspan=3,sticky='w',pady=(1,5))
        ttk.Label(device,text='Адрес консоли',style='Panel.TLabel').grid(row=2,column=0,sticky='w',padx=(0,8))
        self.control(ttk.Entry(device,textvariable=self.host)).grid(row=2,column=1,sticky='ew',pady=2)
        self.control(ttk.Button(device,text='Где найти?',style='Glass.TButton',command=self.connection_help)).grid(row=2,column=2,padx=(8,0),sticky='ew')
        ttk.Label(device,text='Куда установить',style='Panel.TLabel').grid(row=3,column=0,sticky='w',padx=(0,8))
        self.storage_names=('SD 1 · основная','SD 2 · дополнительная','USB-накопитель')
        self.storage_choice=tk.StringVar(value=self.storage_names[core.STORAGE.index(self.storage.get())])
        storage_box=self.control(ttk.Combobox(device,textvariable=self.storage_choice,values=self.storage_names,state='readonly'),'readonly')
        storage_box.grid(row=3,column=1,sticky='ew',pady=2)
        storage_box.bind('<<ComboboxSelected>>',lambda _:self.storage.set(core.STORAGE[self.storage_names.index(self.storage_choice.get())]))
        def sync_storage(*_):
            if self.storage.get() in core.STORAGE:self.storage_choice.set(self.storage_names[core.STORAGE.index(self.storage.get())])
        self.storage.trace_add('write',sync_storage)
        self.control(ttk.Checkbutton(device,text='Запомнить эту консоль',variable=self.remember,style='Panel.TCheckbutton'),
                     'normal' if self.store else 'disabled').grid(row=4,column=1,columnspan=2,sticky='w',pady=(2,0))

        secure_border,secure=self.aero.panel(settings_body,(18,15));secure_border.pack(side='left',fill='both',expand=True)
        secure.columnconfigure(1,weight=1)
        ttk.Label(secure,text='Дополнительные параметры SFTP',style='Section.TLabel').grid(row=0,column=0,columnspan=3,sticky='w',pady=(0,10))
        ttk.Label(secure,text='Порт',style='Panel.TLabel').grid(row=1,column=0,sticky='w')
        self.control(ttk.Entry(secure,textvariable=self.port,width=12)).grid(row=1,column=1,sticky='w',pady=4)
        self.control(ttk.Checkbutton(secure,text='Стандартный пароль muOS',variable=self.standard_password,style='Panel.TCheckbutton')).grid(row=2,column=0,columnspan=2,sticky='w',pady=6)
        ttk.Label(secure,text='Другой пароль',style='Panel.TLabel').grid(row=3,column=0,sticky='w')
        self.custom_password_entry=self.control(ttk.Entry(secure,textvariable=self.password,show='•'))
        self.custom_password_entry.grid(row=3,column=1,sticky='ew',pady=4)
        self.standard_password.trace_add('write',lambda *_:self.refresh_password())
        ttk.Label(secure,text='Пароль не сохраняется. Сверяй отпечаток ключа SFTP с доверенным источником.',style='Muted.TLabel',wraplength=405,justify='left').grid(row=4,column=0,columnspan=3,sticky='w',pady=(12,6))
        self.control(ttk.Button(secure,text='Забыть привязку…',style='Glass.TButton',command=self.forget),'normal' if self.store else 'disabled').grid(row=5,column=0,columnspan=2,sticky='w')
        ttk.Button(secure,text='Готово → Главная',style='Primary.TButton',command=lambda:self.dashboard.show('home')).grid(row=5,column=2,sticky='e')
        bar=ttk.Frame(library);bar.pack(fill='x',pady=(0,12))
        ttk.Label(bar,text='Мои игры',style='Page.TLabel').pack(side='left')
        self.scan_button=self.control(ttk.Button(bar,text='Обновить библиотеку',style='Primary.TButton',command=self.scan_library));self.scan_button.pack(side='right')
        self.library_caption=tk.StringVar(value='На ПК ещё не проверено')
        ttk.Label(library,textvariable=self.library_caption,style='PageHint.TLabel').pack(anchor='w',pady=(0,10))
        filters=ttk.Frame(library);filters.pack(fill='x',pady=(0,10))
        self.filter_buttons={}
        for key,title in [('all','Все поддерживаемые'),('Steam','Steam'),('GOG','GOG')]:
            b=ttk.Button(filters,text=title,style='Selected.TButton' if key=='all' else 'Game.TButton',command=lambda k=key:self.set_library_filter(k))
            b.pack(side='left',padx=(0,7));self.filter_buttons[key]=b
        ttk.Label(filters,text='Steam и GOG показывают найденные установки',style='PageHint.TLabel').pack(side='right')
        scroll_box=ttk.Frame(library);scroll_box.pack(fill='both',expand=True)
        self.library_canvas=tk.Canvas(scroll_box,bg='#e0e9df',highlightthickness=0,height=420)
        scrollbar=ttk.Scrollbar(scroll_box,orient='vertical',command=self.library_canvas.yview)
        self.library_canvas.configure(yscrollcommand=scrollbar.set)
        self.library_canvas.pack(side='left',fill='both',expand=True);scrollbar.pack(side='right',fill='y')
        self.list_frame=ttk.Frame(self.library_canvas)
        for col in range(3):self.list_frame.columnconfigure(col,weight=1,uniform='games')
        item_id=self.library_canvas.create_window((0,0),window=self.list_frame,anchor='nw')
        self.list_frame.bind('<Configure>',lambda _:self.library_canvas.configure(scrollregion=self.library_canvas.bbox('all')))
        self.library_canvas.bind('<Configure>',lambda e:self.library_canvas.itemconfigure(item_id,width=e.width))
        self.game_buttons={};self.game_images={}
        for i,rid in enumerate(self.ids):
            name=rid.removeprefix('pm:').removesuffix('.zip')+'.png'
            try:pic=tk.PhotoImage(master=self.root,file=str(Path(__file__).resolve().parent/'artwork'/name))
            except tk.TclError:pic=self.aero.icons[i%len(self.aero.icons)]
            self.game_images[rid]=pic
            b=self.control(ttk.Button(self.list_frame,text=core.RECIPES[rid].title+'\nНе проверено',image=pic,compound='top',style='GameTile.TButton',command=lambda rid=rid:self.choose_game_on_pc(rid)))
            self.game_buttons[rid]=b;b.bind('<MouseWheel>',lambda e:self.library_canvas.yview_scroll(-int(e.delta/120),'units'))
        self.library_canvas.bind('<MouseWheel>',lambda e:self.library_canvas.yview_scroll(-int(e.delta/120),'units'))
        self.library_empty=ttk.Label(self.list_frame,text='Нет найденных установок в этом магазине.\nВыбери «Все поддерживаемые» или обнови библиотеку.',style='PageHint.TLabel',justify='center')
        self.refresh_library_grid()
        ttk.Label(transfer,text='Передача',style='Page.TLabel').pack(anchor='w',pady=(0,8))
        body=ttk.Frame(transfer);body.pack(fill='both',expand=True)
        self.transfer_view=TransferView(body,self.aero,core.RECIPES[self.active_id])
        self.transfer_view.pack(side='right',fill='both',expand=True,padx=(12,0))
        work=ttk.Frame(body);work.pack(side='left',fill='both',expand=True)
        mode_border,mode=self.aero.panel(work);mode_border.pack(fill='both',expand=True,pady=(0,5))
        ttk.Label(mode,text='Где выбрать игру?',style='Section.TLabel').pack(anchor='w')
        opts=ttk.Frame(mode,style='Panel.TFrame');opts.pack(fill='x',pady=(5,6))
        self.mode_buttons={}
        self.mode_buttons['console']=self.control(ttk.Button(opts,text='На Anbernic (проще)',style='Selected.TButton',command=lambda:self.set_mode('console')))
        self.mode_buttons['pc']=self.control(ttk.Button(opts,text='На компьютере',style='Game.TButton',command=lambda:self.set_mode('pc')))
        for b in self.mode_buttons.values():b.pack(side='left',fill='x',expand=True,padx=(0,4))
        self.mode_body=ttk.Frame(mode,style='Panel.TFrame');self.mode_body.pack(fill='both',expand=True)
        self.console_help=ttk.Frame(self.mode_body,style='Panel.TFrame')
        ttk.Label(self.console_help,text='Установка прямо с консоли',style='Section.TLabel').pack(anchor='w',pady=(2,4))
        ttk.Label(self.console_help,text='Если порт ещё не установлен: A в AnberHub → закончить установку в PortMaster.\n\n1. Нажми «Начать установку» ниже.\n2. На Anbernic выбери игру и нажми Y, затем A.\n3. Подтверди копирование на ПК.',
                  style='Panel.TLabel',justify='left',wraplength=520).pack(anchor='w',fill='x',pady=(0,7))
        ttk.Label(self.console_help,text='Link сам найдёт игру в Steam или GOG. Если не найдёт, предложит выбрать папку.',
                  style='Muted.TLabel',wraplength=520,justify='left').pack(anchor='w')
        self.pc_form=ttk.Frame(self.mode_body,style='Panel.TFrame');self.pc_form.columnconfigure(1,weight=1)
        ttk.Label(self.pc_form,text='Игра',style='Panel.TLabel').grid(row=0,column=0,sticky='w',padx=(0,8))
        self.chooser=self.control(ttk.Combobox(self.pc_form,state='readonly',values=[core.RECIPES[i].title for i in self.ids]),'readonly')
        self.chooser.grid(row=0,column=1,sticky='ew',pady=2)
        self.chooser.bind('<<ComboboxSelected>>',lambda _:self.choose_game_on_pc(self.ids[self.chooser.current()]))
        self.control(ttk.Button(self.pc_form,text='Найти игру',style='Glass.TButton',command=lambda:self.start('find'))).grid(row=0,column=2,padx=(8,0),sticky='ew')
        ttk.Label(self.pc_form,text='Папка игры',style='Panel.TLabel').grid(row=1,column=0,sticky='w',pady=4)
        self.control(ttk.Entry(self.pc_form,textvariable=self.source)).grid(row=1,column=1,sticky='ew')
        self.control(ttk.Button(self.pc_form,text='Выбрать…',style='Glass.TButton',command=self.browse)).grid(row=1,column=2,padx=(8,0),sticky='ew')
        self.control(ttk.Button(self.pc_form,text='Проверить, что нужно',style='Glass.TButton',command=lambda:self.start('check'))).grid(row=2,column=1,sticky='w',pady=(4,0))
        ttk.Label(self.pc_form,text='Можно не указывать папку: Link попробует найти игру автоматически.',
                  style='Muted.TLabel',wraplength=510,justify='left').grid(row=3,column=0,columnspan=3,sticky='w',pady=(5,0))

        action_border,actions=self.aero.panel(work);action_border.pack(fill='x')
        ttk.Label(actions,text='Перенести файлы',style='Section.TLabel').pack(anchor='w')
        ttk.Label(actions,text='Сначала установи сам порт через PortMaster. В AnberHub нажми A на карточке игры.',
                  style='Muted.TLabel',wraplength=520,justify='left').pack(anchor='w',pady=(1,6))
        buttons=ttk.Frame(actions,style='Panel.TFrame');buttons.pack(fill='x')
        self.primary_button=self.control(ttk.Button(buttons,text='Начать установку',style='Primary.TButton',command=self.primary_action))
        self.primary_button.pack(side='left',fill='x',expand=True,padx=(0,8))
        self.mode='console';self.set_mode('console')

        status_border,status=self.aero.panel(frame,(12,5));status_border.pack(side='bottom',fill='x',pady=(7,0))
        top=ttk.Frame(status,style='Panel.TFrame');top.pack(fill='x')
        ttk.Label(top,textvariable=self.status,style='Status.TLabel',wraplength=900,justify='left').pack(side='left',fill='x',expand=True)
        self.percent=tk.StringVar(value='0%')
        self.stop_button=ttk.Button(top,text='Остановить',style='Glass.TButton',command=self.stop,state='disabled');self.stop_button.pack(side='right',padx=(12,0))
        ttk.Label(top,textvariable=self.percent,style='Section.TLabel').pack(side='right')
        self.bar=ttk.Progressbar(status,maximum=100,length=640);self.bar.pack(fill='x',pady=(3,3))

        self._home_layout(home)
        self.dashboard.pack(fill='both',expand=True)
        self.dashboard.show('home',animate=False)
        self.refresh_password()

    def _home_layout(self,home):
        ttk.Label(home,text='Главная',style='Page.TLabel').pack(anchor='w',pady=(0,12))
        hero_border,hero=self.aero.panel(home,(20,12));hero_border.pack(fill='x',pady=(0,14))
        self.dashboard.hero(hero).pack(side='left',padx=(0,24))
        details=ttk.Frame(hero,style='Panel.TFrame');details.pack(side='left',fill='both',expand=True)
        ttk.Label(details,text='Твоя консоль',style='Hero.TLabel').pack(anchor='w')
        ttk.Label(details,textvariable=self.host,style='Section.TLabel').pack(anchor='w',pady=(8,2))
        ttk.Label(details,textvariable=self.storage_choice,style='Muted.TLabel').pack(anchor='w')
        ttk.Label(details,text='Подключение проверяется при запуске передачи.',style='Muted.TLabel').pack(anchor='w',pady=(2,10))
        self.control(ttk.Button(details,text='Начать установку с консоли',style='Primary.TButton',command=self.start_from_home)).pack(anchor='w',pady=(0,7))
        ttk.Button(details,text='Настроить подключение',style='Glass.TButton',command=lambda:self.dashboard.show('settings')).pack(anchor='w')
        tiles=ttk.Frame(home);tiles.pack(fill='both',expand=True)
        for i,(title,desc,mark,page) in enumerate((('МОИ ИГРЫ','Steam  /  GOG\nПоддерживаемые порты','▦','library'),('ПЕРЕДАЧА','ПК → Anbernic\nПроверка и копирование','↔','transfer'),('НАСТРОЙКИ','Адрес, карта, SFTP\nПривязка консоли','⚙','settings'))):
            tiles.columnconfigure(i,weight=1,uniform='tile');tiles.rowconfigure(0,weight=1)
            b=ttk.Button(tiles,text=f'{mark}  {title}\n{desc}',style='DashTile.TButton',command=lambda p=page:self.dashboard.show(p));b.grid(row=0,column=i,sticky='nsew',padx=(0,10 if i!=2 else 0))

    def start_from_home(self):
        if self.busy:return
        self.set_mode('console');self.dashboard.show('transfer');self.start('wait')

    def refresh_password(self):
        if hasattr(self,'custom_password_entry'):
            self.custom_password_entry.configure(state='disabled' if self.busy or self.standard_password.get() else 'normal')

    def set_library_filter(self,kind):
        self.library_filter=kind
        for key,button in self.filter_buttons.items():button.configure(style='Selected.TButton' if key==kind else 'Game.TButton')
        self.refresh_library_grid()

    def refresh_library_grid(self):
        found=[rid for rid in self.ids if self.library_state.get(rid)]
        ordered=found+[rid for rid in self.ids if rid not in found]
        if self.library_filter!='all':ordered=[rid for rid in ordered if any(store==self.library_filter for store,_ in self.library_hits.get(rid,()))]
        for b in self.game_buttons.values():b.grid_remove()
        self.library_empty.grid_remove()
        for i,rid in enumerate(ordered):self.game_buttons[rid].grid(row=i//3,column=i%3,sticky='ew',padx=6,pady=6)
        if not ordered:self.library_empty.grid(row=0,column=0,columnspan=3,pady=50)
        self.library_canvas.yview_moveto(0)

    def scan_library(self):
        if self.library_scanning or self.busy or self.closing:return
        self.library_scanning=True;self.library_state={};self.library_hits={};self.refresh_library_grid()
        self.scan_button.configure(state='disabled')
        self.library_caption.set('Проверяю Steam и GOG…')
        for rid,b in self.game_buttons.items():b.configure(text=core.RECIPES[rid].title+'\nИщу…')
        def worker():
            for rid in self.ids:
                try:hits=core.discover(core.RECIPES[rid]);error=False
                except (OSError,ValueError,RuntimeError):hits=[];error=True
                self.events.put(('library_item',rid,hits,error))
            self.events.put(('library_done',))
        threading.Thread(target=worker,daemon=True,name='Link-LibraryScan').start()
    def library_item(self,rid,hits,error):
        self.library_state[rid]=bool(hits)
        self.library_hits[rid]=tuple(hits)
        title=core.RECIPES[rid].title
        if hits:
            store,path=hits[0];label='✓ Найдена · '+ ' / '.join(dict.fromkeys(x[0] for x in hits))
            if not self.sources.get(rid):self.sources[rid]=str(path)
            if rid==self.active_id and not self.source.get().strip() and not self.busy:
                self.source.set(str(path))
        else:label='Не удалось проверить' if error else 'Не найдена на ПК'
        self.game_buttons[rid].configure(text=title+'\n'+label)
    def library_done(self):
        self.library_scanning=False
        self.scan_button.configure(state='disabled' if self.busy else 'normal')
        self.library_caption.set(f'Найдено: {sum(self.library_state.values())} из {len(self.ids)}')
        found=[rid for rid in self.ids if self.library_state.get(rid)]
        self.refresh_library_grid()
        if found and not self.user_selected and not self.busy and not self.source.get().strip():
            self.switch_recipe(found[0])
    def set_mode(self,mode):
        if self.busy:return
        self.mode=mode
        self.transfer_view.set_mode(mode)
        for key,b in self.mode_buttons.items():b.configure(style='Selected.TButton' if key==mode else 'Game.TButton')
        self.console_help.pack_forget();self.pc_form.pack_forget()
        (self.console_help if mode=='console' else self.pc_form).pack(fill='both',expand=True)
        self.primary_button.configure(text='Начать установку' if mode=='console' else 'Перенести выбранную игру')
        if hasattr(self,'bar'):
            self.root.update_idletasks()
            need=self.root.winfo_reqheight()
            self.root.minsize(max(1120,self.root.winfo_reqwidth()),max(660,need))
            if self.root.winfo_height()<need:self.root.geometry(f'{self.root.winfo_width()}x{need+8}')
    def choose_game_on_pc(self,rid):
        if self.busy:return
        self.user_selected=True
        self.switch_recipe(rid)
        if self.library_filter!='all':
            hit=next((path for store,path in self.library_hits.get(rid,()) if store==self.library_filter),None)
            if hit is not None:self.source.set(str(hit))
        self.set_mode('pc');self.dashboard.show('transfer')
    def primary_action(self):
        self.start('wait' if self.mode=='console' else 'push')
    def connection_help(self):
        messagebox.showinfo('Как подключить Anbernic',
            '1. Подключи ПК и Anbernic к одному домашнему Wi-Fi.\n\n'
            '2. На Anbernic открой Configuration → Connectivity → Web Services и включи Secure File Transfer.\n\n'
            '3. Обычно адрес muos.local работает автоматически. Если нет, найди IP в Wi-Fi или Web Dashboard Code и введи его здесь.\n\n'
            '4. Выбери карту, где находятся AnberHub и порт. Включай передачу только в доверенной сети; после установки её можно выключить.',
            parent=self.root)
    def advanced_dialog(self):
        self.dashboard.show('settings')
        return
    def switch_recipe(self, catalog_id):
        self.sources[self.active_id] = self.source.get().strip()
        self.active_id = catalog_id
        self.chooser.current(self.ids.index(catalog_id))
        self.transfer_view.set_recipe(core.RECIPES[catalog_id])
        self.source.set(self.sources.get(catalog_id, ''))
        self.transfer_view.set_source(self.source.get())
        self.transfer_view.set_device(self.host.get(),self.storage.get())
        for rid, button in self.game_buttons.items():
            button.configure(style='SelectedTile.TButton' if rid==catalog_id else 'GameTile.TButton')

    def browse(self):
        folder = filedialog.askdirectory(parent=self.root, mustexist=True, title='Папка с установленной игрой')
        if folder:
            self.source.set(folder)

    def set_busy(self, busy):
        self.busy = busy
        for widget, state in self.widgets:
            widget.configure(state='disabled' if busy else state)
        self.stop_button.configure(state='normal' if busy else 'disabled')
        if self.library_scanning:self.scan_button.configure(state='disabled')
        self.refresh_password()

    def start(self, action):
        if self.busy or self.closing:
            return
        host, port, password = self.host.get().strip(), 0, ''
        if action in ('wait', 'push'):
            try:
                port = int(self.port.get())
                if not host or not (1 <= port <= 65535) or (not self.standard_password.get() and not self.password.get()):
                    raise ValueError()
            except ValueError:
                messagebox.showwarning('Подключение', 'Проверь адрес консоли. Если пароль или порт отличаются от стандартных, укажи их в настройках.', parent=self.root)
                return
            password = 'muos' if self.standard_password.get() else self.password.get()
            self.password.set('')
        self.sources[self.active_id] = self.source.get().strip()
        args = (action, self.active_id, dict(self.sources), host, port, password, self.storage.get())
        self.transfer_view.set_recipe(core.RECIPES[self.active_id],keep_source=True)
        self.transfer_view.set_source(self.source.get())
        self.bar['value'] = 0
        self.percent.set('0%')
        self.status.set('Начинаю…')
        self.cancel.clear()
        self.dashboard.show('transfer')
        self.set_busy(True)
        threading.Thread(target=self.worker, args=args, name='AnberHub-Link', daemon=True).start()

    def worker(self, *args):
        def emit(*event):
            self.events.put(event)

        def ask(kind, *values):
            answer = queue.Queue(maxsize=1)
            emit('question', kind, values, answer)
            while not self.cancel.is_set():
                try:
                    result = answer.get(timeout=.1)
                    if isinstance(result, Exception):
                        raise result
                    return result
                except queue.Empty:
                    pass
            raise InterruptedError('Остановлено.')

        try:
            Session(self.cancel, emit, ask, self.handled).run(*args)
        finally:
            emit('finished')

    def forget(self):
        if self.busy or self.store is None:
            return
        if not messagebox.askyesno('Забыть привязку?', 'Удалить сохранённый адрес, карту и отпечаток ключа? '
                'При следующем подключении нужно будет вручную сверить отпечаток.', default='no', parent=self.root):
            return
        try:
            self.store.forget()
        except (OSError, ValueError) as exc:
            messagebox.showerror('Привязка не удалена', str(exc), parent=self.root)
            return
        self.pair = None
        self.pair_error = ''
        self.remember.set(False)
        self.password.set('')
        self.status.set('Привязка удалена. При следующем подключении Link снова спросит отпечаток.')

    def confirm_device(self, addr, port, fp):
        host = self.host.get().strip().lower().rstrip('.')
        if self.pair_error:
            raise ValueError('Не удалось прочитать сохранённый ключ. Исправь настройки или нажми «Забыть привязку».')
        if self.store:
            try:
                disk = self.store.load()
            except (OSError, ValueError, RecursionError) as exc:
                raise ValueError('Не удалось проверить сохранённую привязку: ' + str(exc)) from exc
            if disk != self.pair:
                raise ValueError('Привязка изменилась вне этого окна. Перезапусти Link и проверь устройство.')
        matches = self.pair and (self.pair['host'], self.pair['port']) == (host, port)
        if matches and self.pair['fingerprint'] != fp:
            raise ValueError('Ключ SSH сохранённой консоли изменился! Пароль не отправлен. '
                    'Проверь устройство. После подтверждения смены ключа нажми «Забыть привязку» и подключись снова.')
        if not matches:
            if self.pair and self.remember.get():
                raise ValueError('Привязана другая консоль. Для разового подключения сними флажок '
                                 '«Запомнить», а для замены привязки нажми «Забыть привязку».')
            remember = bool(self.store and self.remember.get())
            purpose = 'Сохранить отпечаток этой консоли и продолжить?' if remember else 'Подключиться один раз?'
            if not messagebox.askyesno('Проверка консоли',
                    f'Консоль {host}:{port} ({addr})\nОтпечаток ключа SSH:\n{fp}\n\n'
                    f'Сверь отпечаток со своим устройством из доверенного источника. {purpose}',
                    default='no', parent=self.root):
                return False
        if self.store and self.remember.get():
            record = {'host': host, 'port': port, 'storage': self.storage.get(), 'fingerprint': fp}
            if record != self.pair:
                try:
                    self.store.save(record)
                except (OSError, ValueError) as exc:
                    raise ValueError('Не удалось сохранить привязку; пароль не отправлен: ' + str(exc)) from exc
                self.pair = record
        return True

    def dialog(self, kind, args):
        if kind == 'browse':
            return filedialog.askdirectory(parent=self.root, mustexist=True, title=f'Укажи папку: {args[0]}')
        if kind == 'fingerprint':
            return self.confirm_device(*args)
        elif kind == 'request':
            game, host, storage = args
            title, text = 'Запрос с консоли', (f'{host} • {storage}\nИгра: {game}\n\n'
                    'Подобрать твои файлы на ПК? Отправка потребует отдельного подтверждения.')
        elif kind == 'transfer':
            game, src, host, port, storage, count, size, destination = args
            title, text = 'Разрешить передачу?', (f'{game}\nИз папки: {src}\nНа консоль: {host}:{port} • {storage}\n'
                    f'Папка: {destination}\nФайлов: {count} • {mib(size)}\n\n'
                    'Это твоя копия или у тебя есть право использовать эти файлы? Отправить их на эту консоль?')
        else:
            return False
        return messagebox.askyesno(title, text, default='no', parent=self.root)

    def stop(self):
        self.cancel.set()
        self.stop_button.configure(state='disabled')
        self.status.set('Останавливаю… Если консоль не отвечает, жду завершения сетевой операции.')

    def close(self):
        if self.busy:
            self.closing = True
            self.stop()
            # Keep the worker alive to remove its own temporary file and close SFTP.
        else:
            self.root.after_cancel(self.after)
            self.root.destroy()

    def poll(self):
        while True:
            try:
                event, *args = self.events.get_nowait()
            except queue.Empty:
                break
            if event == 'library_item':
                self.library_item(*args)
            elif event == 'library_done':
                self.library_done()
            elif event == 'finished':
                self.set_busy(False)
                self.transfer_view.interrupted()
                if self.closing:
                    self.root.destroy()
                    return
            elif event == 'question':
                kind, values, answer = args
                result = None
                try:
                    if not self.cancel.is_set():
                        result = self.dialog(kind, values)
                except Exception as exc:
                    result = exc
                finally:
                    answer.put(result)
            elif event == 'recipe':
                self.switch_recipe(args[0])
            elif event == 'source':
                rid, path = args
                self.sources[rid] = path
                if self.active_id == rid:
                    self.source.set(path)
            elif event == 'plan':
                rid,src,items=args
                if rid==self.active_id:self.transfer_view.set_plan(core.RECIPES[rid],src,items)
            elif event == 'destination':
                rid,path=args
                if rid==self.active_id:self.transfer_view.set_destination(path)
            elif event in ('status', 'complete', 'error'):
                self.status.set(args[0])
                if event == 'complete':
                    self.bar['value'] = 100
                    self.percent.set('100%')
                    self.transfer_view.complete()
                if event == 'error' and not self.closing:
                    messagebox.showerror('AnberHub Link', args[0], parent=self.root)
            elif event == 'progress':
                n, total, msg = args
                self.bar['value'] = min(100, n * 100 / max(total, 1))
                self.percent.set(f'{int(self.bar["value"])}%')
                self.transfer_view.progress(n,total,msg)
                self.status.set(f'{mib(n)} / {mib(total)} · {msg}')
        self.after = self.root.after(60, self.poll)


def main():
    root = tk.Tk()
    if '--self-test' in sys.argv:
        root.withdraw()
        import paramiko
        app = App(root, profile_store=None)
        root.update_idletasks()
        assert paramiko.__version__ == '4.0.0'
        assert app.port.get() == '2022' and app.active_id in core.RECIPES
        assert app.chooser.get() == core.RECIPES[app.active_id].title and not app.busy
        assert app.dashboard.current=='home' and set(app.dashboard.pages)=={'home','library','transfer','settings'}
        assert all(image.width()==260 and image.height()==145 for image in app.game_images.values())
        assert all(callable(getattr(link_mailbox, n, None)) for n in ('find_request', 'same_request', 'write_status', 'read_status'))
        app.close()
        return
    App(root)
    root.mainloop()


if __name__ == '__main__':
    main()
