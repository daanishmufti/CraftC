"""Phase 5 - Multi-Pass Intermediate Code Optimization.
Runs a 5-pass fixed-point loop per function until convergence:
  Pass 1: Constant Folding & Algebraic Identities (x+0, x*1, x*0, x-x, reflexive comparisons, constant branches)
  Pass 2: Constant & Copy Propagation (basic-block scoped; invalidates globals/fields across calls)
  Pass 3: Strength Reduction (power-of-2 integer * and / lowered to << and >> shifts)
  Pass 4: Local Common Subexpression Elimination (CSE within basic blocks)
  Pass 5: Dead Code & Unreachable Code Elimination (unread pure assignments + post-goto/ret instructions)"""
import difflib
import re
from tac_gen import BINOPS, fmt

SHIFT_OPS = ('<<', '>>')
ALL_BINOPS = BINOPS + SHIFT_OPS
COMMUTATIVE = ('+', '*', '==', '!=')
PURE = set(ALL_BINOPS) | {'=', '=[]', '&'}                 # ops whose only effect is writing `result`
SUB = {**{op: (1, 2) for op in ALL_BINOPS}, '=': (1,), '=[]': (2,), '[]=': (1, 2), 'ifFalse': (1,),
       'param': (1,), 'ret': (1,), 'print': (1,), 'action': (2,)}   # operand slots eligible for propagation
READ = {**SUB, '=[]': (1, 2), '[]=': (1, 2, 3), '&': (1,)}          # operand slots that read a variable
DECL = ('func', 'formal', 'var', 'arr')


def is_num(x):
    return re.fullmatch(r'-?\d+', str(x)) is not None


def pow2_exp(x):
    """If x is a power-of-2 integer >= 2 (up to 2^30), return its exponent k; otherwise None."""
    if not is_num(x):
        return None
    v = int(x)
    if 2 <= v <= (1 << 30) and (v & (v - 1)) == 0:
        return v.bit_length() - 1
    return None


def fold(op, a, b):
    a, b = int(a), int(b)
    if op == '/':
        if b == 0:
            return None                               # leave division by zero to run time
        q = abs(a) // abs(b)
        return q if (a < 0) == (b < 0) else -q        # C-style truncation toward zero
    if op == '<<':
        return a << b if 0 <= b <= 62 else None
    if op == '>>':
        if not (0 <= b <= 62):
            return None
        div = 1 << b
        q = abs(a) // div
        return q if a >= 0 else -q                    # matches signed C division by 2^b
    return int({'+': a + b, '-': a - b, '*': a * b, '<': a < b, '>': a > b, '<=': a <= b,
                '>=': a >= b, '==': a == b, '!=': a != b}[op])


def const_algebraic_pass(fn, stats):
    """Pass 1: Constant folding, constant branch resolution, and algebraic identities."""
    out = []
    for q in fn:
        op, a, b, r = q
        if op in ALL_BINOPS and is_num(a) and is_num(b):
            val = fold(op, a, b)
            if val is not None:
                out.append(('=', str(val), '', r))
                stats['folded'] += 1
                continue
        # Algebraic identities on non-constant / mixed operands
        if op == '+' and b == '0':
            out.append(('=', a, '', r)); stats['algebraic'] += 1; continue
        if op == '+' and a == '0':
            out.append(('=', b, '', r)); stats['algebraic'] += 1; continue
        if op == '-' and b == '0':
            out.append(('=', a, '', r)); stats['algebraic'] += 1; continue
        if op == '-' and a == b:
            out.append(('=', '0', '', r)); stats['algebraic'] += 1; continue
        if op == '*' and (a == '0' or b == '0'):
            out.append(('=', '0', '', r)); stats['algebraic'] += 1; continue
        if op == '*' and b == '1':
            out.append(('=', a, '', r)); stats['algebraic'] += 1; continue
        if op == '*' and a == '1':
            out.append(('=', b, '', r)); stats['algebraic'] += 1; continue
        if op == '/' and b == '1':
            out.append(('=', a, '', r)); stats['algebraic'] += 1; continue
        if op in SHIFT_OPS and b == '0':
            out.append(('=', a, '', r)); stats['algebraic'] += 1; continue
        if op in SHIFT_OPS and a == '0':
            out.append(('=', '0', '', r)); stats['algebraic'] += 1; continue
        if op in ('==', '<=', '>=') and a == b:
            out.append(('=', '1', '', r)); stats['algebraic'] += 1; continue
        if op in ('!=', '<', '>') and a == b:
            out.append(('=', '0', '', r)); stats['algebraic'] += 1; continue
        if op == 'ifFalse' and is_num(a):
            stats['folded'] += 1
            if int(a) != 0:
                continue                              # condition always true: branch never taken
            out.append(('goto', '', '', r))           # condition always false: unconditional jump
            continue
        out.append(q)
    return out


def propagation_pass(fn, glob, stats):
    """Pass 2: Constant and copy propagation inside basic blocks."""
    out, const_env, copy_env = [], {}, {}

    def is_shared(name):
        return name in glob or '__' in name

    for q in fn:
        q = list(q)
        if q[0] in ('label', 'func'):
            const_env.clear()
            copy_env.clear()
        for i in SUB.get(q[0], ()):
            if q[i] in const_env:
                q[i] = const_env[q[i]]
                stats['propagated'] += 1
            elif q[i] in copy_env:
                q[i] = copy_env[q[i]]
                stats['copies'] += 1
        op, a, b, r = q
        if op == '[]=' and r == 'self':
            # Writing via self[k] may alias a flattened field in the caller
            const_env = {k: v for k, v in const_env.items() if '__' not in k}
            copy_env = {k: v for k, v in copy_env.items() if '__' not in k and '__' not in v}
        if op == 'call':
            const_env = {k: v for k, v in const_env.items() if not is_shared(k)}
            copy_env = {k: v for k, v in copy_env.items() if not is_shared(k) and not is_shared(v)}
        if op in PURE or op == 'call':
            if r:
                const_env.pop(r, None)
                copy_env.pop(r, None)
                copy_env = {k: v for k, v in copy_env.items() if v != r}
                if op == '=':
                    if is_num(q[1]):
                        const_env[r] = q[1]
                    elif q[1] and q[1] != r and not is_shared(r):
                        # Resolve transitive copy chain (r = y where y -> x becomes r -> x)
                        copy_env[r] = copy_env.get(q[1], q[1])
        out.append(tuple(q))
    return out


def strength_reduction_pass(fn, stats):
    """Pass 3: Power-of-2 integer multiplications and divisions lowered to bit shifts."""
    out = []
    for q in fn:
        op, a, b, r = q
        if op == '*':
            kb, ka = pow2_exp(b), pow2_exp(a)
            if kb is not None and not is_num(a):
                out.append(('<<', a, str(kb), r)); stats['strength'] += 1; continue
            if ka is not None and not is_num(b):
                out.append(('<<', b, str(ka), r)); stats['strength'] += 1; continue
        elif op == '/':
            kb = pow2_exp(b)
            if kb is not None and not is_num(a):
                out.append(('>>', a, str(kb), r)); stats['strength'] += 1; continue
        out.append(q)
    return out


def local_cse_pass(fn, glob, stats):
    """Pass 4: Local Common Subexpression Elimination within basic blocks."""
    out, exprs = [], {}

    def is_shared(name):
        return name in glob or '__' in name

    def kill_var(v):
        nonlocal exprs
        exprs = {k: h for k, h in exprs.items() if v not in (k[1], k[2], h)}

    for q in fn:
        op, a, b, r = q
        if op in ('label', 'func'):
            exprs.clear()
            out.append(q)
            continue
        if op in ALL_BINOPS or op == '=[]':
            key = (op, min(a, b), max(a, b)) if op in COMMUTATIVE else (op, a, b)
            if key in exprs and exprs[key] != r:
                holder = exprs[key]
                kill_var(r)
                out.append(('=', holder, '', r))
                stats['cse'] += 1
                continue
            kill_var(r)
            if r and r not in (a, b):
                exprs[key] = r
            out.append(q)
            continue
        if op == '[]=':
            exprs = {k: h for k, h in exprs.items() if k[0] != '=[]'}
            out.append(q)
            continue
        if op == 'call':
            exprs = {k: h for k, h in exprs.items()
                     if k[0] != '=[]' and not is_shared(k[1]) and not is_shared(k[2]) and not is_shared(h)}
            if r:
                kill_var(r)
            out.append(q)
            continue
        if op in ('=', '&') and r:
            kill_var(r)
        out.append(q)
    return out


def dce_pass(fn, glob, stats):
    """Pass 5: Unreachable instruction removal and unread pure assignment elimination."""
    while True:
        out, dead = [], False
        for q in fn:                                   # 1) unreachable code after goto/return
            if q[0] in ('label', 'func'):
                dead = False
            if dead and q[0] not in DECL:
                stats['unreachable'] += 1
                continue
            out.append(q)
            dead = q[0] in ('goto', 'ret')
        reads = {q[i] for q in out for i in READ.get(q[0], ())}
        keep = []
        for q in out:                                  # 2) dead local/temp pure assignments
            if q[0] in PURE and q[3] not in reads and q[3] not in glob and '__' not in q[3]:
                stats['dead'] += 1
                continue
            keep.append(q)
        # 3) clean up local `var` declarations whose variable has zero remaining references
        all_refs = {x for q in keep if q[0] != 'var' for x in q[1:] if x and not is_num(x)}
        cleaned = []
        for q in keep:
            if q[0] == 'var' and q[1] not in all_refs and '__' not in q[1]:
                stats['dead_decls'] += 1
                continue
            cleaned.append(q)
        if cleaned == fn:
            return cleaned
        fn = cleaned


def optimize(code):
    """Returns (optimized code, before/after report)."""
    glob = {q[1] for q in code if q[0] in ('global', 'garray')}
    funcs, cur = [], [q for q in code if q[0] in ('global', 'garray')]
    for q in code[len(cur):]:
        if q[0] == 'func':
            funcs.append(cur)
            cur = []
        cur.append(q)
    funcs.append(cur)

    stats = dict(folded=0, algebraic=0, propagated=0, copies=0, strength=0, cse=0, dead=0, dead_decls=0, unreachable=0)
    out = funcs[0]
    for fn in funcs[1:]:
        prev = None
        while fn != prev:                              # fixed-point iteration across all 5 passes
            prev = fn
            fn = const_algebraic_pass(fn, stats)
            fn = propagation_pass(fn, glob, stats)
            fn = strength_reduction_pass(fn, stats)
            fn = local_cse_pass(fn, glob, stats)
            fn = dce_pass(fn, glob, stats)
        out += fn

    removed = len(code) - len(out)
    pct = (100.0 * removed / len(code)) if code else 0.0
    before, after = [fmt(q).strip() for q in code], [fmt(q).strip() for q in out]
    diff = '\n'.join(difflib.unified_diff(before, after, 'out.tac', 'out_opt.tac', lineterm='', n=1))
    report = (
        f'== OPTIMIZATION REPORT: {len(code)} -> {len(out)} instructions (-{pct:.1f}%) ==\n'
        f'Instructions: {len(code)} -> {len(out)}  ({removed} removed, -{pct:.1f}%)\n'
        f"Pass 1 - Constant folding & algebraic: {stats['folded']} folded, {stats['algebraic']} algebraic simplifications\n"
        f"Pass 2 - Constant & copy propagation:  {stats['propagated']} constants, {stats['copies']} copies propagated\n"
        f"Pass 3 - Strength reduction:           {stats['strength']} mul/div ops lowered to bit shifts (<< / >>)\n"
        f"Pass 4 - Local CSE:                    {stats['cse']} redundant expressions reused\n"
        f"Pass 5 - Dead code elimination:        {stats['dead']} unread stores, {stats['dead_decls']} unused locals, {stats['unreachable']} unreachable\n"
        f'\n== BEFORE / AFTER DIFF (- removed, + added) ==\n{diff}'
    )
    return out, report
