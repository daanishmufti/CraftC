"""Phase 6A - x86-64 NASM Machine Code Generation + Peephole Optimizer.
Translates optimized TAC into x86-64 NASM assembly with strength-reduced bit shifts,
immediate stdout flushing (fflush) for real-time live RCON streaming, and a post-codegen
peephole pass (eliminating redundant reloads, fallthrough jumps, and cmp-zero instructions).
Targets: win64 (Windows x64 ABI: rcx/rdx args, 32-byte shadow space) and linux (System V ABI)."""
import re
from tac_gen import fmt
from optimizer import is_num

ARITH = {'+': ['add rax, rbx'], '-': ['sub rax, rbx'], '*': ['imul rax, rbx'], '/': ['cqo', 'idiv rbx']}
SHIFTS = ('<<', '>>')
SETCC = {'<': 'setl', '>': 'setg', '<=': 'setle', '>=': 'setge', '==': 'sete', '!=': 'setne'}
VARS = {**{op: (1, 2, 3) for op in list(ARITH) + list(SHIFTS) + list(SETCC)}, '=': (1, 3), '=[]': (1, 2, 3),
        '[]=': (1, 2, 3), '&': (1, 3), 'ifFalse': (1,), 'param': (1,), 'call': (3,), 'ret': (1,),
        'print': (1,), 'action': (2,)}
FORMATS = {'say': '%lld', 'MOVE': 'MOVE %lld', 'HIT': 'HIT %lld', 'ZOMBIE_HIT': 'ZOMBIE_HIT %lld',
           'STAMINA': 'STAMINA %lld', 'EAT': 'EAT %lld'}
DECLS = ('formal', 'var', 'arr', 'global', 'garray')


class CodeGen:
    def __init__(self, code, target):
        self.code, self.target, self.out, self.pending = code, target, [], []
        self.globals = {q[1]: q for q in code if q[0] in ('global', 'garray')}

    def e(self, *lines):
        self.out += ['    ' + l for l in lines]

    def fname(self, n):
        return n if n == 'main' else f'F_{n}'

    # ---------- frame layout: declarations in order (ascending addresses), then temporaries ----------
    def layout(self, fn):
        self.formals = {q[1]: 16 + 8 * int(q[2]) for q in fn if q[0] == 'formal'}
        order = [(q[1], int(q[2]) if q[0] == 'arr' else 1) for q in fn if q[0] in ('var', 'arr')]
        self.arrays = {q[1] for q in fn if q[0] == 'arr'}
        known = {n for n, _ in order} | set(self.formals) | set(self.globals)
        for q in fn:
            for i in VARS.get(q[0], ()):
                if q[i] and not is_num(q[i]) and q[i] not in known:
                    order.append((q[i], 1))
                    known.add(q[i])
        words = sum(s for _, s in order)
        self.slots, k = {}, 0
        for name, size in order:
            self.slots[name] = -(8 + 8 * words) + 8 * k
            k += size
        return 8 * words + (8 if words % 2 == 0 else 0)  # keeps rsp 16-byte aligned after push rbx

    def loc(self, x):
        if x in self.slots:
            return f'rbp{self.slots[x]:+d}'
        if x in self.formals:
            return f'rbp+{self.formals[x]}'
        return f'rel G_{x}'

    def load(self, reg, x):
        self.e(f'mov {reg}, {x}' if is_num(x) else f'mov {reg}, [{self.loc(x)}]')

    def store(self, x, reg='rax'):
        self.e(f'mov [{self.loc(x)}], {reg}')

    def base(self, x):     # address of an array's element 0 -> rbx (self holds a pointer already)
        is_arr = x in self.arrays or (x not in self.slots and self.globals.get(x, ('',))[0] == 'garray')
        self.e(f'lea rbx, [{self.loc(x)}]' if is_arr else f'mov rbx, [{self.loc(x)}]')

    def printf(self, tag, x):
        self.load('rax', x)
        if self.target == 'win64':
            self.e(f'lea rcx, [rel fmt_{tag}]', 'mov rdx, rax', 'sub rsp, 32',
                   'call printf', 'xor ecx, ecx', 'call fflush', 'add rsp, 32')
        else:
            self.e(f'lea rdi, [rel fmt_{tag}]', 'mov rsi, rax', 'xor eax, eax',
                   'call printf wrt ..plt', 'xor edi, edi', 'call fflush wrt ..plt')

    # ---------- one TAC instruction -> assembly ----------
    def instr(self, q):
        op, a, b, r = q
        if op in DECLS:
            return
        if op != 'label':
            self.out.append(f'    ; {fmt(q).strip()}')
        if op == 'func':
            self.out += [f'{self.fname(a)}:']
            self.e('push rbp', 'mov rbp, rsp', 'push rbx', f'sub rsp, {self.frame}')
        elif op == '=':
            self.load('rax', a)
            self.store(r)
        elif op in ARITH:
            self.load('rax', a)
            self.load('rbx', b)
            self.e(*ARITH[op])
            self.store(r)
        elif op == '<<':
            self.load('rax', a)
            if is_num(b):
                self.e(f'shl rax, {int(b)}')
            else:
                self.load('rcx', b)
                self.e('shl rax, cl')
            self.store(r)
        elif op == '>>':
            # Signed division by 2^k with C-style truncation toward zero for negative numbers
            self.load('rax', a)
            k = int(b)
            if k == 1:
                self.e('cqo', 'sub rax, rdx', 'sar rax, 1')
            else:
                self.e('cqo', f'and rdx, {(1 << k) - 1}', 'add rax, rdx', f'sar rax, {k}')
            self.store(r)
        elif op in SETCC:
            self.load('rax', a)
            self.load('rbx', b)
            self.e('cmp rax, rbx', f'{SETCC[op]} al', 'movzx rax, al')
            self.store(r)
        elif op == 'ifFalse':
            self.load('rax', a)
            self.e('cmp rax, 0', f'je .{r}')
        elif op == 'goto':
            self.e(f'jmp .{r}')
        elif op == 'label':
            self.out.append(f'.{r}:')
        elif op == '=[]':
            self.base(a)
            self.load('rax', b)
            self.e('mov rax, [rbx + rax*8]')
            self.store(r)
        elif op == '[]=':
            self.base(r)
            self.load('rax', a)
            self.e('lea rbx, [rbx + rax*8]')
            self.load('rax', b)
            self.e('mov [rbx], rax')
        elif op == '&':
            self.e(f'lea rax, [{self.loc(a)}]')
            self.store(r)
        elif op == 'param':
            self.pending.append(a)
        elif op == 'call':
            n, pad = len(self.pending), 8 * (len(self.pending) % 2)
            if pad:
                self.e('sub rsp, 8')
            for x in reversed(self.pending):
                self.load('rax', x)
                self.e('push rax')
            self.e(f'call {self.fname(a)}', f'add rsp, {8 * n + pad}')
            if r:
                self.store(r)
            self.pending = []
        elif op == 'ret':
            self.load('rax', a)
            self.e('lea rsp, [rbp-8]', 'pop rbx', 'pop rbp', 'ret')
        elif op == 'print':
            self.printf('say', a)
        elif op == 'action':
            self.printf(a, b)

    def peephole(self, lines):
        """Post-codegen peephole optimizer across comment-separated instructions."""
        reloads, zero_tests, jumps = 0, 0, 0
        # Pass A: eliminate `mov [slot], rax` immediately followed by `mov rax, [slot]`
        res = []
        last_store_slot = None
        for line in lines:
            s = line.strip()
            if not s or s.startswith(';'):
                res.append(line)
                continue
            m_load = re.fullmatch(r'mov rax, \[([^\]]+)\]', s)
            if m_load and last_store_slot == m_load.group(1):
                reloads += 1
                continue
            m_store = re.fullmatch(r'mov \[([^\]]+)\], rax', s)
            last_store_slot = m_store.group(1) if m_store else None
            if s == 'cmp rax, 0':
                line = '    test rax, rax'
                zero_tests += 1
            res.append(line)

        # Pass B: eliminate `jmp .Lx` when the next non-comment line is `.Lx:`
        final = []
        n = len(res)
        for idx, line in enumerate(res):
            m_jmp = re.fullmatch(r'\s*jmp (\.[A-Za-z0-9_]+)', line)
            if m_jmp:
                tgt = m_jmp.group(1) + ':'
                j = idx + 1
                while j < n and (not res[j].strip() or res[j].strip().startswith(';')):
                    j += 1
                if j < n and res[j].strip() == tgt:
                    jumps += 1
                    continue
            final.append(line)

        summary = (f'; Peephole pass: removed {reloads} redundant reload(s), '
                   f'{jumps} fallthrough jump(s), tightened {zero_tests} zero-test(s)')
        final.insert(1, summary)
        return final

    def generate(self):
        o = self.out
        o += [f'; CraftC generated x86-64 NASM assembly (target: {self.target})', 'default rel',
              'extern printf', 'extern fflush', 'global main', '', 'section .data']
        o += [f'fmt_{k}: db "{v}", 10, 0' for k, v in FORMATS.items()]
        for name, q in self.globals.items():
            o.append(f'G_{name}: ' + (f'times {q[2]} dq 0' if q[0] == 'garray' else f'dq {q[3]}'))
        o += ['', 'section .text']
        fn = []
        for q in self.code + [('func',)]:
            if q[0] == 'func' and fn:
                self.frame = self.layout(fn)
                o.append('')
                for x in fn:
                    self.instr(x)
                fn = []
            if q[0] not in ('global', 'garray'):
                fn.append(q)
        if self.target == 'linux':
            o.append('\nsection .note.GNU-stack noalloc noexec nowrite progbits')
        return '\n'.join(self.peephole(o))


def generate_asm(code, target='win64'):
    return CodeGen(code, target).generate()
