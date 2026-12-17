"""CraftC Visual IDE: syntax-highlighted editor with line numbers, 8 compiler phase tabs
(including Optimized TAC diff colors and compiled .mcfunction datapack preview), one-click
local Minecraft 1.21.4 server launcher, and live RCON connection telemetry.

Run from the repository root:  python ui/gui.py"""
import os
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, filedialog

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'compiler'))
sys.path.insert(0, os.path.join(ROOT, 'minecraft'))
from driver import compile_source, run_exe       # noqa: E402
from rcon_client import ping_rcon                # noqa: E402

BG = '#1e1f22'
PANEL = '#2b2d30'
GUTTER = '#232528'
BORDER = '#393b40'
FG = '#dfe1e5'
MUTED = '#8b949e'
ACCENT = '#5fb236'
ACCENT_HOVER = '#7cd14f'
ERR = '#f06c6c'
AMBER = '#e3b341'

TABS = [
    ('tokens', 'Tokens'),
    ('ast', 'AST'),
    ('semantic', 'Semantic'),
    ('tac', 'Raw TAC'),
    ('opt', 'Optimized TAC'),
    ('asm', 'x86-64 ASM'),
    ('mcf', '.mcfunction'),
    ('run', 'Live RCON'),
]
ERROR_TAB = {'Lexical': 'tokens', 'Syntax': 'ast', 'Semantic': 'semantic', 'Build': 'asm'}
TARGET_LABELS = ['win64 + mcfunction', 'win64', 'linux', 'mcfunction']
TARGET_MAP = {'win64 + mcfunction': 'dual', 'win64': 'win64', 'linux': 'linux', 'mcfunction': 'mcfunction'}
BUILD = os.path.join(ROOT, 'build')
UI_FONT = ('Segoe UI', 9, 'bold')
CODE_FONT = ('Consolas', 10)

KW_PATTERN = re.compile(r'\b(int|craft|block|entity|if|else|while|drop)\b')
ACT_PATTERN = re.compile(r'\b(say|move|hit|zombieHit|useStamina|eat)\b')
TYPE_DECL_PATTERN = re.compile(r'\b(?:block|entity)\s+([A-Za-z_][A-Za-z0-9_]*)')
NUM_PATTERN = re.compile(r'\b\d+\b')
CMT_PATTERN = re.compile(r'//[^\n]*')


class IDE:
    def __init__(self, root):
        self.root, self.res, self.q = root, None, queue.Queue()
        self.rcon_state = (False, 0.0)
        self._hl_after = None
        self.path = os.path.join(ROOT, 'samples', 'zombie_fight.craft')

        root.title('CraftC IDE')
        root.geometry('1400x820')
        root.configure(bg=BG)

        st = ttk.Style()
        st.theme_use('clam')
        st.configure('TNotebook', background=BG, borderwidth=0)
        st.configure('TNotebook.Tab', background=PANEL, foreground=FG, padding=(12, 6), font=UI_FONT)
        st.map('TNotebook.Tab', background=[('selected', ACCENT)], foreground=[('selected', '#111111')])
        st.configure('TCombobox', fieldbackground=PANEL, background=PANEL, foreground=FG)

        # ---------- Top Toolbar ----------
        bar = tk.Frame(root, bg=BG)
        bar.pack(fill='x', padx=12, pady=8)

        icon = tk.Canvas(bar, width=24, height=24, bg=BG, highlightthickness=0)
        icon.create_rectangle(2, 2, 22, 22, fill='#2e6b1e', outline='#7ee787', width=2)
        icon.create_rectangle(6, 6, 18, 18, fill=ACCENT, outline='#b6f299', width=1)
        icon.pack(side='left', padx=(0, 7))
        tk.Label(bar, text='CraftC', bg=BG, fg=FG, font=('Segoe UI', 16, 'bold')).pack(side='left', padx=(0, 16))

        buttons = [
            ('Open', self.open, False),
            ('Save', self.save, False),
            ('Compile  F5', self.compile, True),
            ('Run Console', self.run_console, True),
            ('Run in Minecraft', self.run_minecraft, True),
            ('Deploy Datapack', self.run_datapack, False),
            ('Start MC Server', self.start_mc_server, False),
        ]
        for text, cmd, primary in buttons:
            btn = tk.Button(
                bar, text=text, command=cmd, font=UI_FONT, relief='flat', padx=11, pady=5, bd=0,
                bg=ACCENT if primary else PANEL, fg='#111111' if primary else FG,
                activebackground=ACCENT_HOVER if primary else '#3a3d42',
                activeforeground='#111111' if primary else FG, cursor='hand2',
            )
            btn.pack(side='left', padx=3)

        self.target = tk.StringVar(value=TARGET_LABELS[0])
        cb = ttk.Combobox(bar, textvariable=self.target, values=TARGET_LABELS, width=19, state='readonly', font=('Segoe UI', 9))
        cb.pack(side='right', padx=(4, 0))
        tk.Label(bar, text='Target:', bg=BG, fg=MUTED, font=UI_FONT).pack(side='right')

        # ---------- Split Workspace Panes ----------
        panes = tk.PanedWindow(root, orient='horizontal', bg=BG, sashwidth=6, bd=0)
        panes.pack(fill='both', expand=True, padx=12, pady=(0, 6))

        # Left Pane: Breadcrumb + Line Numbers + Code Editor
        left = tk.Frame(panes, bg=PANEL, highlightbackground=BORDER, highlightthickness=1)
        self.breadcrumb = tk.Label(left, text='samples / zombie_fight.craft', anchor='w', bg='#232528', fg=MUTED,
                                   font=('Consolas', 9), padx=10, pady=5)
        self.breadcrumb.pack(fill='x')

        ed_wrap = tk.Frame(left, bg=PANEL)
        ed_wrap.pack(fill='both', expand=True)

        self.linenos = tk.Text(ed_wrap, width=4, padx=6, pady=6, takefocus=0, bd=0, bg=GUTTER, fg=MUTED,
                               font=CODE_FONT, state='disabled', wrap='none', cursor='arrow')
        self.linenos.pack(side='left', fill='y')

        ed_scroll = tk.Scrollbar(ed_wrap, orient='vertical')
        ed_scroll.pack(side='right', fill='y')

        self.editor = tk.Text(ed_wrap, bg=PANEL, fg=FG, insertbackground=FG, relief='flat', bd=0, padx=8, pady=6,
                              font=CODE_FONT, undo=True, wrap='none', selectbackground='#3d5a80',
                              yscrollcommand=self._on_editor_scroll)
        self.editor.pack(side='left', fill='both', expand=True)
        ed_scroll.config(command=self._on_scrollbar)
        self._ed_scroll = ed_scroll

        self.editor.tag_configure('kw', foreground='#7ee787', font=('Consolas', 10, 'bold'))
        self.editor.tag_configure('act', foreground='#d2a8ff')
        self.editor.tag_configure('ty', foreground='#79c0ff', font=('Consolas', 10, 'bold'))
        self.editor.tag_configure('num', foreground='#ffa657')
        self.editor.tag_configure('cmt', foreground=MUTED)
        self.editor.tag_configure('err', background='#5c2b2b')

        self.editor.bind('<KeyRelease>', self._schedule_highlight)
        self.editor.bind('<MouseWheel>', lambda e: self.root.after(1, self._sync_linenos))
        panes.add(left, width=560)

        # Right Pane: 8-Tab Compiler Phase Inspector
        self.nb = ttk.Notebook(panes)
        panes.add(self.nb)
        self.tabs = {}
        for key, title in TABS:
            self.tabs[key] = self._make_viewer(self.nb)
            self.nb.add(self.tabs[key]['frame'], text=title)

        # ---------- Bottom Status Bar ----------
        footer = tk.Frame(root, bg=GUTTER, highlightbackground=BORDER, highlightthickness=1)
        footer.pack(fill='x', side='bottom')
        self.status = tk.Label(footer, anchor='w', bg=GUTTER, fg=FG, font=('Segoe UI', 9), padx=10, pady=4)
        self.status.pack(side='left', fill='x', expand=True)
        self.rcon_lbl = tk.Label(footer, anchor='e', bg=GUTTER, fg=MUTED, font=('Segoe UI', 9), padx=10, pady=4,
                                 text='○ Local MC Server Offline  |  UTF-8 | LF | CraftC')
        self.rcon_lbl.pack(side='right')

        root.bind('<F5>', lambda e: self.compile())
        root.bind('<Control-s>', lambda e: self.save())
        root.bind('<Control-o>', lambda e: self.open())

        self.load(self.path)
        self.compile()
        self.poll_queue()
        self.start_rcon_heartbeat()

    def _make_viewer(self, parent):
        frame = tk.Frame(parent, bg=PANEL)
        ysb = tk.Scrollbar(frame, orient='vertical')
        xsb = tk.Scrollbar(frame, orient='horizontal')
        txt = tk.Text(frame, bg=PANEL, fg=FG, insertbackground=FG, relief='flat', bd=0, padx=10, pady=8,
                      font=CODE_FONT, wrap='none', selectbackground='#3d5a80',
                      yscrollcommand=ysb.set, xscrollcommand=xsb.set)
        ysb.config(command=txt.yview)
        xsb.config(command=txt.xview)
        ysb.pack(side='right', fill='y')
        xsb.pack(side='bottom', fill='x')
        txt.pack(side='left', fill='both', expand=True)

        txt.tag_configure('add', background='#1d3824', foreground='#7ee787')
        txt.tag_configure('del', background='#3d1f23', foreground='#ff7b72')
        txt.tag_configure('hdr', foreground='#7ee787', font=('Consolas', 10, 'bold'))
        txt.tag_configure('cmt', foreground=MUTED)
        return {'frame': frame, 'text': txt}

    def _on_editor_scroll(self, *args):
        self._ed_scroll.set(*args)
        self.linenos.yview_moveto(args[0])

    def _on_scrollbar(self, *args):
        self.editor.yview(*args)
        self.linenos.yview(*args)

    def _sync_linenos(self):
        first, _ = self.editor.yview()
        self.linenos.yview_moveto(first)

    def _schedule_highlight(self, _event=None):
        if self._hl_after:
            self.root.after_cancel(self._hl_after)
        self._hl_after = self.root.after(80, self.highlight_editor)

    def highlight_editor(self):
        src = self.editor.get('1.0', 'end-1c')
        lines = src.count('\n') + 1
        self.linenos.configure(state='normal')
        self.linenos.delete('1.0', 'end')
        self.linenos.insert('1.0', '\n'.join(str(i) for i in range(1, lines + 1)))
        self.linenos.configure(state='disabled')
        self._sync_linenos()

        for tag in ('kw', 'act', 'ty', 'num', 'cmt'):
            self.editor.tag_remove(tag, '1.0', 'end')

        user_types = set(TYPE_DECL_PATTERN.findall(src))
        for m in NUM_PATTERN.finditer(src):
            self.editor.tag_add('num', f'1.0+{m.start()}c', f'1.0+{m.end()}c')
        for m in KW_PATTERN.finditer(src):
            self.editor.tag_add('kw', f'1.0+{m.start()}c', f'1.0+{m.end()}c')
        for m in ACT_PATTERN.finditer(src):
            self.editor.tag_add('act', f'1.0+{m.start()}c', f'1.0+{m.end()}c')
        if user_types:
            ty_rx = re.compile(r'\b(' + '|'.join(re.escape(t) for t in user_types) + r')\b')
            for m in ty_rx.finditer(src):
                self.editor.tag_add('ty', f'1.0+{m.start()}c', f'1.0+{m.end()}c')
        for m in CMT_PATTERN.finditer(src):
            self.editor.tag_add('cmt', f'1.0+{m.start()}c', f'1.0+{m.end()}c')

    def put(self, key, text, color=FG):
        w = self.tabs[key]['text']
        w.delete('1.0', 'end')
        w.insert('1.0', text)
        w.configure(fg=color)
        for tag in ('add', 'del', 'hdr', 'cmt'):
            w.tag_remove(tag, '1.0', 'end')
        if color != FG:
            return
        for idx, line in enumerate(text.splitlines(), start=1):
            s = line.lstrip()
            if line.startswith('== ') or line.startswith('# =='):
                w.tag_add('hdr', f'{idx}.0', f'{idx}.end')
            elif key == 'opt' and line.startswith('+') and not line.startswith('+++'):
                w.tag_add('add', f'{idx}.0', f'{idx}.end')
            elif key == 'opt' and line.startswith('-') and not line.startswith('---') and not line.startswith('----'):
                w.tag_add('del', f'{idx}.0', f'{idx}.end')
            elif key in ('asm', 'mcf') and (s.startswith(';') or s.startswith('#')):
                w.tag_add('cmt', f'{idx}.0', f'{idx}.end')

    def say(self, msg, color=FG):
        self.status.configure(text=msg, fg=color)

    def _update_breadcrumb(self, path):
        try:
            rel = os.path.relpath(path, ROOT).replace('\\', ' / ')
        except ValueError:
            rel = os.path.basename(path)
        self.breadcrumb.configure(text=rel)

    def load(self, path):
        with open(path, encoding='utf-8') as f:
            self.editor.delete('1.0', 'end')
            self.editor.insert('1.0', f.read())
        self.path = path
        self._update_breadcrumb(path)
        self.highlight_editor()
        self.say(f'Opened {path}')

    def open(self):
        p = filedialog.askopenfilename(initialdir=os.path.join(ROOT, 'samples'), filetypes=[('CraftC', '*.craft')])
        if p:
            self.load(p)
            self.compile()

    def save(self):
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write(self.editor.get('1.0', 'end-1c'))
        self.say(f'Saved {self.path}', ACCENT)

    def compile(self):
        self.editor.tag_remove('err', '1.0', 'end')
        tgt = TARGET_MAP.get(self.target.get(), 'dual')
        self.res = compile_source(self.editor.get('1.0', 'end-1c'), BUILD, tgt)
        for key, _ in TABS[:-1]:
            self.put(key, self.res.get(key, ''))
        if 'error' in self.res:
            phase, msg = self.res['error']
            err_tab = ERROR_TAB.get(phase, 'tokens')
            self.put(err_tab, msg, ERR)
            self.nb.select(self.tabs[err_tab]['frame'])
            for n in re.findall(r'Line (\d+):', msg):
                if int(n) > 0:
                    self.editor.tag_add('err', f'{n}.0', f'{n}.end')
            self.say(f'✗ {phase} analysis failed — see highlighted lines', ERR)
            return False
        out_label = self.res.get('exe') or self.res.get('datapack') or BUILD
        self.say(f'✓ Compiled all 6 phases + mcfunction datapack → {out_label}', ACCENT)
        return True

    def run_console(self):
        if not self.compile():
            return
        if 'exe' not in self.res:
            self.put('run', 'Select a native target ("win64 + mcfunction" or "win64") to run on console.', AMBER)
            self.nb.select(self.tabs['run']['frame'])
            return
        try:
            code, out = run_exe(self.res['exe'])
            self.put('run', out + f'\n[process exited with code {code}]')
        except Exception as e:
            self.put('run', f'Could not run {self.res["exe"]}: {e}', ERR)
        self.nb.select(self.tabs['run']['frame'])

    def run_minecraft(self):
        if not self.compile():
            return
        if 'exe' not in self.res:
            return self.run_datapack()
        self.put('run', 'Streaming compiled program actions live to Minecraft 1.21.4 over RCON...\n')
        self.nb.select(self.tabs['run']['frame'])
        bridge = os.path.join(ROOT, 'minecraft', 'mc_bridge.py')
        self._spawn_bridge([sys.executable, '-u', bridge, self.res['exe']])

    def run_datapack(self):
        if not self.compile():
            return
        self.put('run', 'Deploying compiled craftc_pack Datapack and executing /function craftc:main...\n')
        self.nb.select(self.tabs['run']['frame'])
        bridge = os.path.join(ROOT, 'minecraft', 'mc_bridge.py')
        self._spawn_bridge([sys.executable, '-u', bridge, '--datapack'])

    def _spawn_bridge(self, cmd):
        def worker():
            p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            for line in p.stdout:
                self.q.put(line)
            self.q.put(f'[bridge exited with code {p.wait()}]\n')
        threading.Thread(target=worker, daemon=True).start()

    def start_mc_server(self):
        bat = os.path.join(ROOT, 'mc_server', 'start_server.bat')
        if os.name == 'nt':
            subprocess.Popen(['cmd.exe', '/c', 'start', 'CraftC Minecraft 1.21.4 Server', bat],
                             cwd=os.path.join(ROOT, 'mc_server'))
            self.say('Launching local Minecraft 1.21.4 server window (wait for "RCON running on 0.0.0.0:25575")...', AMBER)
        else:
            self.say('Run mc_server/setup_and_start.ps1 in a terminal to launch the local server.', AMBER)

    def poll_queue(self):
        w = self.tabs['run']['text']
        while not self.q.empty():
            w.insert('end', self.q.get())
            w.see('end')
        self.root.after(80, self.poll_queue)

    def start_rcon_heartbeat(self):
        def loop():
            while True:
                ok, ms, _ = ping_rcon()
                self.rcon_state = (ok, ms)
                threading.Event().wait(2.5)
        threading.Thread(target=loop, daemon=True).start()
        self._refresh_rcon_badge()

    def _refresh_rcon_badge(self):
        ok, ms = self.rcon_state
        if ok:
            self.rcon_lbl.configure(
                text=f'● Local MC Server RCON Connected (localhost:25575 • {ms:.1f}ms)  |  UTF-8 | LF | CraftC',
                fg=ACCENT,
            )
        else:
            self.rcon_lbl.configure(
                text='○ Local MC Server Offline  |  UTF-8 | LF | CraftC',
                fg=MUTED,
            )
        self.root.after(1200, self._refresh_rcon_badge)


if __name__ == '__main__':
    root = tk.Tk()
    IDE(root)
    root.mainloop()
