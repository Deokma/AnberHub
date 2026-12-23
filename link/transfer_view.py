"""Live, read-only visualization of the user-approved transfer plan."""
import tkinter as tk
from tkinter import ttk
from collections import defaultdict
import math,time
from aero import PANEL,INK,MUTED,BORDER,mix

def size_text(n):
    if n<1024:return f'{n} Б'
    if n<1024**2:return f'{n/1024:.1f} КиБ'
    if n<1024**3:return f'{n/1024**2:.1f} МиБ'
    return f'{n/1024**3:.2f} ГиБ'

class TransferView:
    def __init__(self,parent,aero,recipe):
        self.border, inner=aero.panel(parent,(10,8))
        self.mode='console';self.recipe=recipe;self.stage='recipe';self.src='';self.host='muos.local';self.storage='Primary Storage';self.dest=''
        self.plan=None; self.done=0; self.total=0; self.current='';self.rows={};self.groups={};self.group_members={};self.file_group={};self.verified=set();self.animation=None
        ttk.Label(inner,text='Карта передачи',style='Section.TLabel').pack(anchor='w')
        ttk.Label(inner,text='Игра на ПК → данные → SD-карта',style='Muted.TLabel').pack(anchor='w',pady=(1,5))
        self.canvas=tk.Canvas(inner,width=330,height=134,bg='#eaf4f9',highlightthickness=1,highlightbackground='#a9c5d5')
        self.canvas.pack(fill='x');self.canvas.bind('<Configure>',lambda _:self.draw())
        self.caption=tk.StringVar();self.destination=tk.StringVar()
        ttk.Label(inner,textvariable=self.caption,style='Section.TLabel',wraplength=330).pack(anchor='w',pady=(7,3))
        ttk.Label(inner,textvariable=self.destination,style='Muted.TLabel',wraplength=330,justify='left').pack(anchor='w',fill='x',pady=(0,6))
        row=ttk.Frame(inner,style='Panel.TFrame');row.pack(fill='both',expand=True)
        self.tree=ttk.Treeview(row,columns=('size','state'),show='tree headings',height=8,selectmode='browse')
        self.tree.heading('#0',text='Данные для игры',anchor='w');self.tree.heading('size',text='Объём',anchor='e');self.tree.heading('state',text='Статус',anchor='center')
        self.tree.column('#0',width=153,minwidth=105,stretch=True);self.tree.column('size',width=77,minwidth=65,stretch=False,anchor='e');self.tree.column('state',width=85,minwidth=70,stretch=False,anchor='center')
        scroll=ttk.Scrollbar(row,orient='vertical',command=self.tree.yview);self.tree.configure(yscrollcommand=scroll.set)
        self.tree.pack(side='left',fill='both',expand=True);scroll.pack(side='right',fill='y')
        self.tree.tag_configure('expected',foreground='#6b7e87')
        self.tree.tag_configure('checked',foreground='#246585')
        self.tree.tag_configure('working',foreground='#166f95',background='#e5f5fc')
        self.tree.tag_configure('verified',foreground='#176b43',background='#eaf7ef')
        self.footer=tk.StringVar()
        ttk.Label(inner,textvariable=self.footer,style='Muted.TLabel',wraplength=330,justify='left').pack(anchor='w',pady=(6,0))
        self.set_recipe(recipe)
        self.animation=self.canvas.after(100,self.tick);self.canvas.bind('<Destroy>',self.destroy)

    def pack(self,**kw):self.border.pack(**kw)
    def destroy(self,event):
        if event.widget==self.canvas and self.animation:
            try:self.canvas.after_cancel(self.animation)
            except tk.TclError:pass
    def tick(self):
        if self.canvas.winfo_exists():
            if self.stage=='transferring' and self.canvas.winfo_ismapped():self.draw()
            self.animation=self.canvas.after(100,self.tick)
    def set_mode(self,mode):
        self.mode=mode;self.refresh_text();self.draw()
    def set_device(self,host,storage):
        host=host or 'Не указана'
        changed=host!=self.host or storage!=self.storage
        self.host=host;self.storage=storage
        if changed:
            self.dest=''
            if self.plan is not None:
                self.set_plan(self.recipe,self.src,self.plan)
                return
        self.refresh_text();self.draw()
    def set_source(self,path):
        if path!=self.src:
            self.src=path
            # A new path invalidates an old file manifest, never show it as verified.
            self.set_recipe(self.recipe,keep_source=True)
        else:self.refresh_text();self.draw()
    def set_recipe(self,recipe,keep_source=False):
        self.recipe=recipe
        if not keep_source:self.src=''
        self.stage='recipe';self.plan=None;self.dest='';self.done=self.total=0;self.verified=set();self.current=''
        self.tree.delete(*self.tree.get_children());self.rows={};self.groups={};self.group_members={};self.file_group={}
        for name in recipe.required_files:self.tree.insert('','end',text='▧ '+name,values=('—','Нужно'),tags=('expected',))
        for name in recipe.required_dirs:self.tree.insert('','end',text='▰ '+name+'/',values=('—','Нужно'),tags=('expected',))
        if recipe.file_patterns:
            node=self.tree.insert('','end',text='▰ Компоненты игры',values=('—','По наличию'),tags=('expected',))
            for pattern in recipe.file_patterns:
                self.tree.insert(node,'end',text=pattern,values=('—',''),tags=('expected',))
        self.refresh_text();self.draw()
    def set_plan(self,recipe,src,items):
        if recipe.catalog_id!=self.recipe.catalog_id:self.set_recipe(recipe)
        self.src=src;self.plan=tuple(items);self.total=sum(n for _,n in items);self.done=0;self.stage='checked';self.verified=set();self.current=''
        self.tree.delete(*self.tree.get_children());self.rows={};self.groups={};self.group_members={};self.file_group={}
        buckets=defaultdict(list)
        for name,n in items:
            first=name.split('/')[0]
            key='@components' if '/' not in name and name not in recipe.required_files and len(items)>20 else first
            buckets[key].append((name,n))
        required_dirs=set(recipe.required_dirs)
        for name in recipe.required_dirs:buckets.setdefault(name,[])
        ordered=list(recipe.required_files)+list(recipe.required_dirs)+[k for k in buckets if k not in recipe.required_files and k not in required_dirs]
        for first in ordered:
            children=buckets.get(first,[])
            if not children and first not in required_dirs:continue
            is_dir=first=='@components' or first in required_dirs or any('/' in n for n,_ in children)
            if not is_dir:
                name,n=children[0];node=self.tree.insert('','end',text='▧ '+name,values=(size_text(n),'Есть'),tags=('checked',));self.rows[name]=node
            else:
                count=len(children);total=sum(n for _,n in children);node=self.tree.insert('','end',text='▰ '+('Компоненты игры' if first=='@components' else first+'/'),values=(size_text(total),f'{count} ф.'),tags=('checked',))
                self.groups[first]=node;self.group_members[first]={n for n,_ in children}
                for name,_ in children:self.file_group[name]=first
                for name,n in children[:180]:
                    kid=self.tree.insert(node,'end',text=name.split('/',1)[-1],values=(size_text(n),'Есть'),tags=('checked',));self.rows[name]=kid
                if count>180:self.tree.insert(node,'end',text=f'… ещё {count-180} файлов',values=('',''),tags=('expected',))
        self.refresh_text();self.draw()
    def set_destination(self,path):
        self.dest=path;self.refresh_text();self.draw()
    def progress(self,done,total,msg):
        self.stage='transferring';self.done=min(max(0,done),max(0,total));self.total=total
        statuses=(('Отправляю: ','Передача','working'),('Восстановлено: ','В кеше','checked'),('Уже на консоли: ','Совпало','verified'),('Проверено: ','Сверено','verified'))
        for prefix,label,tag in statuses:
            if msg.startswith(prefix):
                name=msg[len(prefix):];self.current=name
                node=self.rows.get(name)
                if node:
                    vals=self.tree.item(node,'values');self.tree.item(node,values=(vals[0],label),tags=(tag,))
                if tag=='verified':self.verified.add(name)
                first=self.file_group.get(name,name.split('/')[0])
                if first in self.groups:
                    g=self.groups[first];vals=self.tree.item(g,'values')
                    complete=len(self.group_members[first]&self.verified)
                    self.tree.item(g,values=(vals[0],f'{complete}/{len(self.group_members[first])}'),tags=('verified' if complete==len(self.group_members[first]) else 'working',))
                break
        self.refresh_text();self.draw()
    def complete(self):
        self.stage='complete';self.done=self.total
        for node in list(self.rows.values())+list(self.groups.values()):
            vals=self.tree.item(node,'values')
            self.tree.item(node,values=(vals[0],'Сверено'),tags=('verified',))
        self.refresh_text();self.draw()
    def interrupted(self):
        if self.stage=='transferring':
            self.stage='interrupted';self.refresh_text();self.draw()
    def refresh_text(self):
        label={'recipe':'Требуемые файлы','checked':'Файлы готовы к передаче','transferring':'Передача и проверка','complete':'Данные проверены на SD','interrupted':'Передача не завершена'}[self.stage]
        self.caption.set(label)
        target=self.dest if self.dest else f'{self.storage} / [ROMS/]Ports/{self.recipe.port_dir}/'+('/'.join(self.recipe.destination_suffix))
        self.destination.set(('Папка назначения: ' if self.dest else 'Ожидаемая папка: ')+target)
        if self.plan is None:self.footer.set('Пример файлов для выбранной игры. Link сам проверит их после запроса с Anbernic.' if self.mode=='console' else 'Выбери папку и нажми «Проверить, что нужно», чтобы узнать реальные размеры.')
        elif self.stage=='complete':self.footer.set(f'{len(self.plan)} файлов · {size_text(self.total)} · сверено. Запуск игры отдельно.')
        elif self.stage=='interrupted':self.footer.set('Итоговые данные не подтверждены. Повтори передачу после устранения причины.')
        elif self.stage=='transferring':self.footer.set(f'{size_text(self.done)} из {size_text(self.total)} · {self.current or "Подготовка"}')
        else:self.footer.set(f'{len(self.plan)} файлов · {size_text(self.total)} · локально проверены, ещё не отправлены.')
    def draw(self):
        c=self.canvas
        if not c.winfo_exists():return
        w=max(315,c.winfo_width());h=134;c.delete('all')
        for y in range(h):c.create_line(0,y,w,y,fill=mix('#f9ffff','#d4e8f2',y/h))
        lx=54;rx=w-54;mid=w/2;yc=51
        good=self.stage=='complete';active=self.stage=='transferring'
        # PC monitor and little handheld, drawn as original vector icons.
        c.create_rectangle(lx-35,15,lx+35,68,fill='#244b68',outline='#91b9cc',width=2)
        c.create_rectangle(lx-30,20,lx+30,60,fill='#f5fcff',outline='#407fa6')
        c.create_rectangle(lx-24,25,lx+24,33,fill='#a5d5eb',outline='')
        c.create_rectangle(lx-24,36,lx+24,41,fill='#ccdfeb',outline='')
        c.create_rectangle(lx-24,44,lx+12,50,fill='#b1cde0',outline='')
        c.create_line(lx,67,lx,75,fill='#557e96',width=4);c.create_line(lx-23,76,lx+23,76,fill='#557e96',width=3)
        c.create_rectangle(rx-42,25,rx+42,68,fill='#254762',outline='#8fb9cc',width=2)
        c.create_rectangle(rx-19,30,rx+19,63,fill='#e3f3fa',outline='#78a7bf')
        c.create_line(rx-34,47,rx-23,47,fill='#b6d6e9',width=3);c.create_line(rx-29,41,rx-29,53,fill='#b6d6e9',width=3)
        for dx,dy in [(33,0),(27,-6),(27,6),(21,0)]:c.create_oval(rx+dx-2,47+dy-2,rx+dx+2,47+dy+2,fill='#cbeef7',outline='')
        color='#2ca46c' if good else '#3a9dd0' if active else '#86aebf'
        a=lx+38;b=rx-44
        c.create_line(a,yc,b,yc,fill=color,width=3,arrow='last')
        if active:
            phase=(time.monotonic()*28)%(max(1,b-a))
            for k in range(2):
                x=a+((phase+k*(b-a)/2)%max(1,b-a))
                c.create_oval(x-4,yc-4,x+4,yc+4,fill='#effffd',outline='#2a9bd1',width=2)
        c.create_text(mid,33,text='Домашний Wi-Fi',fill='#40647a',font=('Segoe UI Semibold',9))
        c.create_text(lx,89,text='ПК',fill=INK,font=('Segoe UI Semibold',12))
        c.create_text(rx,89,text='Anbernic',fill=INK,font=('Segoe UI Semibold',12))
        c.create_text(lx,106,text='Папка выбрана' if self.src else ('Автопоиск' if self.mode=='console' else 'Выбери файлы'),fill=MUTED,font=('Segoe UI',8))
        c.create_text(rx,106,text=('SD: проверено' if good else 'SD-карта'),fill=('#176b43' if good else MUTED),font=('Segoe UI',8))
        if self.total:
            f=min(1,max(0,self.done/self.total));c.create_rectangle(18,119,w-18,125,fill='#c3d8e5',outline='')
            if f:c.create_rectangle(18,119,18+(w-36)*f,125,fill=color,outline='')
