"""Original dashboard navigation and artwork, inspired by late-2000s console UI."""
import math
import time
import tkinter as tk
from tkinter import ttk
from aero import mix

class Dashboard(ttk.Frame):
    SECTIONS=(('home','Главная'),('library','Мои игры'),('transfer','Передача'),('settings','Настройки'))
    def __init__(self,parent,aero):
        super().__init__(parent)
        self.aero=aero;self.current=None;self.animation=None;self.generation=0
        self.pages={};self.nav={}
        navigation=tk.Frame(self,bg='#334e38',padx=6,pady=5)
        navigation.pack(fill='x',pady=(0,12))
        for i,(key,title) in enumerate(self.SECTIONS):
            b=ttk.Button(navigation,text=title,style='Nav.TButton',command=lambda k=key:self.show(k))
            b.pack(side='left',fill='x',expand=True,padx=3);self.nav[key]=b
            self.winfo_toplevel().bind(f'<Control-Key-{i+1}>',lambda _,k=key:self.show(k))
        self.viewport=ttk.Frame(self);self.viewport.pack(fill='both',expand=True)
        for key,_ in self.SECTIONS:self.pages[key]=ttk.Frame(self.viewport,padding=(4,0))
        self.bind('<Destroy>',self._destroy)

    def _destroy(self,event):
        if event.widget==self and self.animation is not None:
            try:self.after_cancel(self.animation)
            except tk.TclError:pass
            self.animation=None

    def show(self,key,animate=True):
        if key not in self.pages:raise ValueError('Unknown dashboard page')
        if key==self.current:return
        previous=self.current;self.current=key;self.generation+=1;generation=self.generation
        if self.animation is not None:
            self.after_cancel(self.animation);self.animation=None
        for k,b in self.nav.items():b.configure(style='ActiveNav.TButton' if k==key else 'Nav.TButton')
        for k,p in self.pages.items():
            if k not in (previous,key):p.place_forget()
        dest=self.pages[key]
        if previous is None or not animate or not self.winfo_ismapped():
            if previous:self.pages[previous].place_forget()
            dest.place(relx=0,rely=0,relwidth=1,relheight=1);dest.lift();return
        old=self.pages[previous]
        order=[k for k,_ in self.SECTIONS];direction=1 if order.index(key)>order.index(previous) else -1
        old.place(relx=0,rely=0,relwidth=1,relheight=1)
        dest.place(relx=direction,rely=0,relwidth=1,relheight=1);dest.lift()
        started=time.monotonic()
        def step():
            if generation!=self.generation:return
            t=min(1.,(time.monotonic()-started)/.20);e=1-(1-t)**3
            old.place_configure(relx=-direction*e);dest.place_configure(relx=direction*(1-e))
            if t<1:self.animation=self.after(16,step)
            else:old.place_forget();dest.place_configure(relx=0);self.animation=None
        step()

    def hero(self,parent):
        c=tk.Canvas(parent,width=365,height=177,bg='#34593a',highlightthickness=0)
        for y in range(177):
            c.create_line(0,y,365,y,fill=mix('#99d459','#1b4835',y/176))
        c.create_oval(-50,-80,440,170,outline='#cbe9ac',width=2)
        c.create_oval(-100,-115,440,110,outline='#d5f5c5',width=2)
        # Original vector handheld silhouette, not a copied logo.
        c.create_rectangle(57,30,315,144,fill='#1d342a',outline='#e8f4dc',width=2)
        c.create_rectangle(64,36,308,138,fill='#466b43',outline='#233b30',width=2)
        c.create_rectangle(111,44,260,131,fill='#0e2727',outline='#a0bb94',width=2)
        for y in range(47,129):c.create_line(114,y,258,y,fill=mix('#6bba71','#244f4c',(y-47)/81))
        c.create_line(129,110,163,72,194,99,238,55,fill='#dceec4',width=3,smooth=True)
        c.create_rectangle(75,76,103,84,fill='#dce9d5',outline='');c.create_rectangle(85,65,93,95,fill='#dce9d5',outline='')
        for x,y in ((281,67),(294,80),(281,93),(268,80)):c.create_oval(x-5,y-5,x+5,y+5,fill='#d8e6d3',outline='#183e31')
        c.create_oval(78,108,95,125,fill='#243b33',outline='#a9c5a1');c.create_oval(276,108,293,125,fill='#243b33',outline='#a9c5a1')
        c.create_text(186,159,text='PC   ›   Wi-Fi   ›   ANBERNIC',font=('Segoe UI Semibold',10),fill='#f2f9e9')
        return c
