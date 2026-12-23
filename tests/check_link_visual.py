"""Native visual state checks: no real files, device, or settings."""
import sys,tkinter as tk
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'link'))
from AnberHubLink import App
import link_core as core
def main():
    root=tk.Tk();root.withdraw()
    try:
        app=App(root,profile_store=None);root.update_idletasks()
        v=app.transfer_view
        assert len(v.tree.get_children())==4 and v.plan is None
        app.source.set('D:/fixture');v.set_plan(core.DEFAULT_RECIPE,app.source.get(),[('critter.dat',100),('master.dat',100),('patch000.dat',50),('data/test.bin',50)])
        assert v.total==300 and v.stage=='checked'
        v.set_destination('/Primary Storage/ROMS/Ports/fallout2')
        v.progress(150,300,'Отправляю: master.dat')
        assert v.stage=='transferring' and v.done==150
        assert v.tree.item(v.rows['master.dat'],'values')[1]=='Передача'
        v.complete();assert v.stage=='complete'
        app.storage.set('Secondary Storage');assert v.stage=='checked' and v.dest==''
        app.source.set('D:/different');assert v.stage=='recipe' and v.plan is None
        app.game_buttons['pm:sonic.mania.zip'].invoke()
        assert app.chooser.get()=='Sonic Mania' and len(v.tree.get_children())==1
        app.user_selected=False
        app.source.set('')
        app.sources.clear()
        app.library_item('pm:stardewvalleymainline.zip',[('Steam',Path('D:/fixture-stardew'))],False)
        app.library_item('pm:fallout2.zip',[],False)
        app.library_done()
        assert app.active_id=='pm:stardewvalleymainline.zip'
        assert 'Найдена · Steam' in app.game_buttons[app.active_id].cget('text')
        assert '\\n' not in app.game_buttons[app.active_id].cget('text')
        assert app.library_caption.get().startswith('Найдено: 1')
        print('Visual recipe/plan, library discovery, transfer state, invalidation: PASS')
    finally: root.destroy()
if __name__=='__main__':main()
