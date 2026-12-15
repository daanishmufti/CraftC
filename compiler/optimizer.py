"""Phase 5 - Intermediate Code Optimization.
Pass 1: Constant Folding & Propagation (inside basic blocks).
Pass 2: Dead Code Elimination (unread side-effect-free assignments + unreachable code)."""
import difflib
import re
from tac_gen import BINOPS, fmt

PURE = set(BINOPS) | {'=', '=[]', '&'}                 # ops whose only effect is writing `result`
SUB = {**{op: (1, 2) for op in BINOPS}, '=': (1,), '=[]': (2,), '[]=': (1, 2), 'ifFalse': (1,),
       'param': (1,), 'ret': (1,), 'print': (1,), 'action': (2,)}   # operand slots that may become constants
READ = {**SUB, '=[]': (1, 2), '[]=': (1, 2, 3), '&': (1,)}         # operand slots that read a variable
DECL = ('func', 'formal', 'var', 'arr')


def is_num(x):
    return re.fullmatch(r'-?\d+', x) is not None


def fold(op, a, b):
    a, b = int(a), int(b)
    if op == '/':
        if b == 0: return None                        # leave division by zero to run time
        q = abs(a) // abs(b)
        return q if (a < 0) == (b < 0) else -q        # C-style truncation toward zero
    return int({'+': a + b, '-': a - b, '*': a * b, '<': a < b, '>': a > b, '<=': a <= b,
                '>=': a >= b, '==': a == b, '!=': a != b}[op])


def constant_pass(fn, glob, stats):
    out, env = [], {}                                 # env: variable -> known constant value
    for q in fn:
        q = list(q)
        if q[0] in ('label', 'func'): env.clear()     # a label is a join point: forget everything
        for i in SUB.get(q[0], ()):
            if q[i] in env: q[i] = env[q[i]]; stats['propagated'] += 1
        op, a, b, r = q
        if op in BINOPS and is_num(a) and is_num(b) and fold(op, a, b) is not None:
            q = ['=', str(fold(op, a, b)), '', r]; stats['folded'] += 1
        if op == 'ifFalse' and is_num(a):
            stats['folded'] += 1
            if int(a): continue                        # condition always true: jump never taken
            q = ['goto', '', '', r]                     # condition always false: jump always taken
        if op == 'call':                               # callee may change globals / fields via self
            env = {k: v for k, v in env.items() if k not in glob and '__' not in k}
        if q[0] in PURE or op == 'call':
            env.pop(r, None)
            if q[0] == '=' and is_num(q[1]): env[r] = q[1]
        out.append(tuple(q))
    return out


def dce_pass(fn, glob, stats):
    while True:
        out, dead = [], False
        for q in fn:                                   # 1) unreachable code after goto/return
            if q[0] in ('label', 'func'): dead = False
            if dead and q[0] not in DECL: stats['unreachable'] += 1; continue
            out.append(q)
            dead = q[0] in ('goto', 'ret')
        reads = {q[i] for q in out for i in READ.get(q[0], ())}
        keep = [q for q in out if not (q[0] in PURE and q[3] not in reads      # 2) dead assignments
                                       and q[3] not in glob and '__' not in q[3])]
        stats['dead'] += len(out) - len(keep)
        if keep == fn: return keep
        fn = keep


def optimize(code):
    """Returns (optimized code, before/after report)."""
    glob = {q[1] for q in code if q[0] in ('global', 'garray')}
    funcs, cur = [], [q for q in code if q[0] in ('global', 'garray')]
    for q in code[len(cur):]:
        if q[0] == 'func': funcs.append(cur); cur = []
        cur.append(q)
    funcs.append(cur)
    stats = dict(folded=0, propagated=0, dead=0, unreachable=0)
    out = funcs[0]
    for fn in funcs[1:]:
        prev = None
        while fn != prev:                              # repeat both passes until nothing changes
            prev = fn
            fn = dce_pass(constant_pass(fn, glob, stats), glob, stats)
        out += fn
    before, after = [fmt(q).strip() for q in code], [fmt(q).strip() for q in out]
    diff = '\n'.join(difflib.unified_diff(before, after, 'out.tac', 'out_opt.tac', lineterm='', n=1))
    report = (f'== OPTIMIZATION REPORT ==\n'
              f'Instructions: {len(code)} -> {len(out)}  ({len(code) - len(out)} removed)\n'
              f"Constant folding: {stats['folded']} expressions/branches evaluated at compile time\n"
              f"Constant propagation: {stats['propagated']} operands replaced by constants\n"
              f"Dead code elimination: {stats['dead']} unread assignments, {stats['unreachable']} unreachable instructions\n"
              f'\n== BEFORE / AFTER DIFF (- removed, + added) ==\n{diff}')
    return out, report
