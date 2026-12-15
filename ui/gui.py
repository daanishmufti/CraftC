"""CraftC IDE (FR-7): editor + Compile / Run Console / Run in Minecraft, one tab per compiler phase.
Run from the repository root:  python ui/gui.py"""
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog, scrolledtext

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'compiler'))
from driver import compile_source, run_exe, DEFAULT_TARGET  # noqa: E402

BG, PANEL, FG, ACCENT, ERR = '#1e1f22', '#2b2d30', '#dfe1e5', '#5fb236', '#f06c6c'
TABS = [('tokens', 'Tokens'), ('ast', 'AST'), ('semantic', 'Semantic Log'), ('tac', 'Raw TAC'),
        ('opt', 'Optimized TAC'), ('asm', 'Assembly'), ('run', 'Runtime Output')]
ERROR_TAB = {'Lexical': 'tokens', 'Syntax': 'ast', 'Semantic': 'semantic', 'Build': 'asm'}
BUILD = os.path.join(ROOT, 'build')
UI = ('Segoe UI', 10, 'bold')


class IDE:
    def __init__(self, root):
        self.root, self.res, self.q = root, None, queue.Queue()
        self.path = os.path.join(ROOT, 'samples', 'zombie_fight.craft')
        root.title('CraftC IDE'); root.geometry('1320x780'); root.configure(bg=BG)
        st = ttk.Style(); st.theme_use('clam')
        st.configure('TNotebook', background=BG, borderwidth=0)
        st.configure('TNotebook.Tab', background=PANEL, foreground=FG, padding=(12, 5), font=UI)
        st.map('TNotebook.Tab', background=[('selected', ACCENT)], foreground=[('selected', '#111')])
        bar = tk.Frame(root, bg=BG); bar.pack(fill='x', padx=10, pady=8)
        tk.Label(bar, text='CraftC', bg=BG, fg=ACCENT, font=('Segoe UI', 17, 'bold')).pack(side='left', padx=(0, 16))
        for text, cmd in [('Open', self.open), ('Save', self.save), ('Compile  F5', self.compile),
                          ('Run Console', self.run_console), ('Run in Minecraft', self.run_minecraft)]:
            main = text[0] in 'CR'
            tk.Button(bar, text=text, command=cmd, font=UI, relief='flat', padx=12, pady=4, bd=0,
                      bg=ACCENT if main else PANEL, fg='#111' if main else FG,
                      activebackground='#7cd14f').pack(side='left', padx=3)
        self.target = tk.StringVar(value=DEFAULT_TARGET)
        ttk.Combobox(bar, textvariable=self.target, values=['win64', 'linux'], width=7,
                     state='readonly').pack(side='right')
        tk.Label(bar, text='Target ', bg=BG, fg=FG, font=UI).pack(side='right')
        panes = tk.PanedWindow(root, orient='horizontal', bg=BG, sashwidth=6, bd=0)
        panes.pack(fill='both', expand=True, padx=10)
        self.editor = self.text(panes); panes.add(self.editor, width=540)
        self.editor.tag_configure('err', background='#5c2b2b')
        self.nb = ttk.Notebook(panes); panes.add(self.nb)
        self.tabs = {}
        for key, title in TABS:
            self.tabs[key] = self.text(self.nb); self.nb.add(self.tabs[key], text=title)
        self.status = tk.Label(root, anchor='w', bg=PANEL, fg=FG, font=('Segoe UI', 10), padx=10, pady=4)
        self.status.pack(fill='x', side='bottom')
        root.bind('<F5>', lambda e: self.compile()); root.bind('<Control-s>', lambda e: self.save())
        self.load(self.path); self.poll()

    def text(self, parent):
        return scrolledtext.ScrolledText(parent, bg=PANEL, fg=FG, insertbackground=FG, relief='flat', bd=0,
                                         font=('Consolas', 11), undo=True, wrap='none', selectbackground='#3d5a80')

    def put(self, key, text, color=FG):
        w = self.tabs[key]; w.delete('1.0', 'end'); w.insert('1.0', text); w.configure(fg=color)

    def say(self, msg, color=FG): self.status.configure(text=msg, fg=color)

    def load(self, path):
        with open(path, encoding='utf-8') as f: self.editor.delete('1.0', 'end'); self.editor.insert('1.0', f.read())
        self.path = path; self.say(f'Opened {path}')

    def open(self):
        p = filedialog.askopenfilename(initialdir=os.path.join(ROOT, 'samples'), filetypes=[('CraftC', '*.craft')])
        if p: self.load(p)

    def save(self):
        with open(self.path, 'w', encoding='utf-8') as f: f.write(self.editor.get('1.0', 'end-1c'))
        self.say(f'Saved {self.path}')

    def compile(self):
        self.editor.tag_remove('err', '1.0', 'end')
        self.res = compile_source(self.editor.get('1.0', 'end-1c'), BUILD, self.target.get())
        for key, _ in TABS[:-1]: self.put(key, self.res.get(key, ''))
        if 'error' in self.res:
            phase, msg = self.res['error']
            self.put(ERROR_TAB.get(phase, 'tokens'), msg, ERR); self.nb.select(self.tabs[ERROR_TAB.get(phase, 'tokens')])
            for n in re.findall(r'Line (\d+):', msg): self.editor.tag_add('err', f'{n}.0', f'{n}.end')
            self.say(f'✗ {phase} analysis failed — see the highlighted lines', ERR)
            return False
        self.say(f"✓ Compiled through all 6 phases → {self.res['exe']}", ACCENT)
        return True

    def run_console(self):
        if not self.compile(): return
        try:
            code, out = run_exe(self.res['exe'])
            self.put('run', out + f'\n[process exited with code {code}]')
        except Exception as e:
            self.put('run', f'Could not run {self.res["exe"]}: {e}', ERR)
        self.nb.select(self.tabs['run'])

    def run_minecraft(self):
        if not self.compile(): return
        self.put('run', 'Replaying program output in Minecraft over RCON...\n'); self.nb.select(self.tabs['run'])
        bridge = os.path.join(ROOT, 'minecraft', 'mc_bridge.py')

        def worker():
            p = subprocess.Popen([sys.executable, '-u', bridge, self.res['exe']], stdout=subprocess.PIPE,
                                 stderr=subprocess.STDOUT, text=True)
            for line in p.stdout: self.q.put(line)
            self.q.put(f'[bridge exited with code {p.wait()}]\n')
        threading.Thread(target=worker, daemon=True).start()

    def poll(self):                       # Tk is single-threaded: the bridge thread feeds a queue
        while not self.q.empty():
            self.tabs['run'].insert('end', self.q.get()); self.tabs['run'].see('end')
        self.root.after(100, self.poll)


if __name__ == '__main__':
    root = tk.Tk()
    IDE(root)
    root.mainloop()
