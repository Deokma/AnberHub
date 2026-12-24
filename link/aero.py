"""Aero-inspired native Tk/ttk palette and procedural artwork.
No third-party assets or network dependency; visual elements don't own app logic.
"""
import math
import time
import tkinter as tk
from tkinter import ttk

BG='#e0e9df'
PANEL='#f5f9f1'
INK='#263d2b'
MUTED='#5c705b'
BORDER='#a1b59c'
ACCENT='#2b77a3'

def rgb(hexstr):
    return tuple(int(hexstr[i:i+2],16) for i in (1,3,5))

def mix(a,b,f):
    u,v=rgb(a),rgb(b)
    return '#%02x%02x%02x'%tuple(round(x+(y-x)*f) for x,y in zip(u,v))

def glossy(master, colors, width=110,height=22):
    top,mid,bottom,edge=colors
    pic=tk.PhotoImage(master=master,width=width,height=height)
    for y in range(height):
        margin=4 if y in (0,height-1) else 2 if y in (1,height-2) else 1
        f=y/(height-1)
        c=mix(top,mid,f/0.48) if f<=.48 else mix(mid,bottom,(f-.48)/.52)
        if y in (0,height-1):c=edge
        pic.put(c,to=(margin,y,width-margin,y+1))
        if 0<y<height-1:
            pic.put(edge,to=(margin,y,margin+1,y+1))
            pic.put(edge,to=(width-margin-1,y,width-margin,y+1))
    return pic

def icon(master,index):
    colors=(('#797e57','#303e35'),('#b1a776','#655137'),('#1686ca','#154e9e'),('#a9553d','#4e283d'))
    bright,dark=colors[index%len(colors)]
    p=tk.PhotoImage(master=master,width=32,height=32)
    for y in range(32):
        m=5 if y in (0,31) else 3 if y in (1,30) else 2
        p.put(mix(bright,dark,y/31),to=(m,y,32-m,y+1))
    # Simple original icons: cartridge, terminal, speed chevrons, crystal.
    for y in range(7,25):
        for x in range(7,25):
            if index<2:
                hit=(8<=x<=23 and 8<=y<=23 and (x in (8,23) or y in (8,23))) or (11<=x<=20 and 11<=y<=14) or (y==20 and x in (12,15,18,20))
                if index==1:hit=hit or (14<=x<=17 and 17<=y<=19)
            elif index==2:
                hit=(abs(y-16-((x-8)*.6))<1.5 or abs(y-16+((x-8)*.6))<1.5 or abs(y-16-((x-13)*.6))<1.2 or abs(y-16+((x-13)*.6))<1.2)
            else:
                hit=abs(abs(x-16)+abs(y-16)-8)<1.6 or x==16
            if hit:p.put('#eef8f7',(x,y))
    return p

class Aero:
    def __init__(self,root):
        self.root=root
        root.configure(background=BG)
        self.style=ttk.Style(root)
        # Clam gives us a predictable image-based button layout across Windows/Linux.
        if 'clam' in self.style.theme_names(): self.style.theme_use('clam')
        for name,bg in [('TFrame',BG),('Panel.TFrame',PANEL),('TLabel',BG),('Panel.TLabel',PANEL)]:
            self.style.configure(name,background=bg,foreground=INK,font=('Segoe UI',10))
        self.style.configure('Panel.TCheckbutton',background=PANEL,foreground=INK,font=('Segoe UI',9))
        self.style.map('Panel.TCheckbutton',background=[('active',PANEL)])
        self.style.configure('Section.TLabel',background=PANEL,foreground=INK,font=('Segoe UI Semibold',12))
        self.style.configure('Muted.TLabel',background=PANEL,foreground=MUTED,font=('Segoe UI',9))
        self.style.configure('Status.TLabel',background=PANEL,foreground=INK,font=('Segoe UI',10))
        self.style.configure('TEntry',padding=5,fieldbackground='#ffffff',foreground=INK,bordercolor='#9bb6c8',lightcolor='#d4e3eb',darkcolor='#b0c6d5')
        self.style.configure('TCombobox',padding=5,fieldbackground='#ffffff',background='#e6f0f8',foreground=INK,arrowcolor='#3b6580',bordercolor='#9bb6c8')
        self.style.map('TCombobox',fieldbackground=[('readonly','#ffffff')],foreground=[('disabled','#8c9da9')])
        self.style.configure('Horizontal.TProgressbar',troughcolor='#d5e3ed',background='#4ac080',bordercolor='#a2bfca',lightcolor='#a4efd0',darkcolor='#4fa87a',thickness=15)
        self.images=[]
        self._button('Glass',('#ffffff','#d8e7ef','#b0ccdd','#7999af'),('#f8ffff','#c3effb','#8acbde','#3e92be'),('#bbdce9','#80bbd5','#b6e0ed','#347b98'))
        self._button('Primary',('#f6ffdf','#c7e9a1','#7fbc64','#537e45'),('#ffffff','#e4facb','#a8d88c','#648f53'),('#c7e4b7','#8abc71','#b4d7a3','#5b8650'))
        self._button('Game',('#ffffff','#e9f1f6','#d0dfe8','#b2c6d4'),('#ffffff','#d2effb','#aed7ea','#699cb7'),('#e3f7fb','#b2dceb','#bce4f1','#6b9db6'),padding=(8,4))
        self._button('Selected',('#f5ffff','#bcf0fc','#82c5e2','#4a8eb0'),('#ffffff','#cff5ff','#a3daf0','#4a8eb0'),('#c1e9f8','#87c7df','#a8daec','#4a8eb0'),padding=(8,4))
        self._button('Nav',('#f0f6e8','#c5d5c2','#9bb69b','#6d8d69'),('#ffffff','#d9efc8','#9fd486','#709867'),('#b5d5a5','#80ba74','#b6d6ab','#4a7845'),padding=(20,7),height=52)
        self._button('ActiveNav',('#f6ffd9','#c5ef8c','#65b848','#3a7332'),('#ffffff','#e3ffb3','#91d85c','#528a3b'),('#d7fac0','#8fcd55','#b9e67c','#4f8542'),padding=(20,7),height=52)
        self._button('DashTile',('#f8fff0','#d3e6c6','#a5c99d','#759c72'),('#ffffff','#ddf8d3','#a6dc80','#648c56'),('#c6e7bf','#9ed37a','#c1e3aa','#577d4f'),padding=(16,8),height=145)
        self._button('GameTile',('#ffffff','#e7efe4','#c7d9c4','#a0b79b'),('#ffffff','#e3f7d8','#a7d78d','#759c68'),('#d5e9cf','#9fcf91','#cce6bf','#73986d'),padding=(9,9),height=220)
        self._button('SelectedTile',('#f4ffdf','#c8ef9f','#8bcf68','#538c43'),('#ffffff','#e7facb','#b0e38b','#689a54'),('#c4e7a5','#91cf68','#bbe59d','#5e9349'),padding=(9,9),height=220)
        for name,font in [('Nav',('Segoe UI Semibold',14)),('ActiveNav',('Segoe UI Semibold',14)),('DashTile',('Segoe UI Semibold',14)),('GameTile',('Segoe UI Semibold',11)),('SelectedTile',('Segoe UI Semibold',11))]:
            self.style.configure(name+'.TButton',font=font,foreground=INK,anchor='center',justify='center')
        self.style.configure('Page.TLabel',background=BG,foreground=INK,font=('Segoe UI Light',25))
        self.style.configure('PageHint.TLabel',background=BG,foreground=MUTED,font=('Segoe UI',10))
        self.style.configure('Hero.TLabel',background=PANEL,foreground=INK,font=('Segoe UI Light',26))
        self.icons=[icon(root,i) for i in range(4)]
    def _button(self,name,normal,hover,pressed,padding=(10,4),height=34):
        pictures=[glossy(self.root,c,height=height) for c in (normal,hover,pressed,('#f1f5f6','#e2e9ed','#dce4e8','#b9c6cc'))]
        self.images.extend(pictures)
        elem='Link'+name+'.background'
        try:
            self.style.element_create(elem,'image',pictures[0],('disabled',pictures[3]),('pressed',pictures[2]),('active',pictures[1]),border=7,sticky='nsew')
            self.style.layout(name+'.TButton',[(elem,{'sticky':'nsew','children':[('Button.focus',{'sticky':'nsew','children':[('Button.padding',{'sticky':'nsew','children':[('Button.label',{'sticky':'nsew'})]})]})]})])
        except tk.TclError:
            # Theme changes/recreated windows must retain ordinary accessible buttons.
            self.style.layout(name+'.TButton',self.style.layout('TButton'))
        self.style.configure(name+'.TButton',font=('Segoe UI Semibold',10),foreground=INK,padding=padding,anchor='w' if name in ('Game','Selected') else 'center')
        self.style.map(name+'.TButton',foreground=[('disabled','#8295a0')])
    def panel(self,parent,pad=(11,6)):
        border=tk.Frame(parent,bg=BORDER,padx=1,pady=1)
        inner=ttk.Frame(border,padding=pad,style='Panel.TFrame');inner.pack(fill='both',expand=True)
        return border,inner
    def header(self,parent):
        c=tk.Canvas(parent,height=74,bg='#284e36',highlightthickness=0)
        begun=time.monotonic()
        state={'width':0,'timer':None}
        def configure(event):
            w=event.width
            state['width']=w
            c.delete('all')
            for y in range(74):
                f=y/73
                color=mix('#a4d76f','#5b973d',f/.48) if f<=.48 else mix('#467e35','#244c32',(f-.48)/.52)
                c.create_line(0,y,w,y,fill=color,tags='base')
            # Aurora streaks are drawn as smooth quadratic shapes; only their control
            # points move. Text and controls don't move or shift on resize.
            for tag,color,width in [('wave1','#b0e38a',2),('wave2','#ddf5b5',3),('wave3','#95c267',1)]:
                c.create_line(0,0,1,1,fill=color,width=width,smooth=True,tags=tag)
            c.create_oval(17,10,71,64,fill='#376337',outline='#c9edf8',width=2)
            c.create_oval(21,14,67,60,fill='#75ac4e',outline='#5ca6c0')
            c.create_rectangle(28,24,60,47,fill='#ecf8fc',outline='#173e58',width=2)
            c.create_rectangle(37,27,53,44,fill='#467d42',outline='')
            c.create_line(30,32,36,32,fill='#153e61',width=2);c.create_line(33,29,33,35,fill='#153e61',width=2)
            c.create_oval(54,31,58,35,fill='#325f82',outline='')
            c.create_text(84,26,text='AnberHub Link',font=('Segoe UI Semibold',24),fill='#f8fdff',anchor='w')
            c.create_text(86,53,text='Библиотека и беспроводная установка портов',font=('Segoe UI',10),fill='#e2f2fa',anchor='w')
            c.create_rectangle(w-200,15,w-17,61,fill='#386339',outline='#8bc5d9')
            c.create_text(w-108,30,text='PC  →  muOS',font=('Segoe UI Semibold',14),fill='#f3feff')
            c.create_text(w-108,47,text='ЛОКАЛЬНАЯ СЕТЬ  /  SFTP',font=('Segoe UI',8),fill='#d5f3f8')
            c.create_line(0,73,w,73,fill='#a7ccdc')
            update_waves()
        def update_waves():
            w=state['width']
            t=(time.monotonic()-begun)*0.45
            for i,tag in enumerate(('wave1','wave2','wave3')):
                y=42+i*12; shift=18*math.sin(t+i*1.2)
                c.coords(tag,w*.28,y+34,w*.47,y-34+shift,w*.67,y+28-shift,w*1.04,y-28)
                c.tag_lower(tag);c.tag_raise(tag,'base')
        def animate():
            if not c.winfo_exists():return
            if c.winfo_ismapped() and state['width']:update_waves()
            state['timer']=c.after(90,animate)
        def destroy(event):
            if event.widget==c and state['timer'] is not None:
                try:c.after_cancel(state['timer'])
                except tk.TclError:pass
        c.bind('<Configure>',configure);c.bind('<Destroy>',destroy)
        state['timer']=c.after(90,animate)
        return c
