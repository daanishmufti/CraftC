"""CraftC driver: runs all six phases, writes every phase's output, then assembles and links.
Usage:  python compiler/driver.py samples/zombie_fight.craft [-o build] [--target win64|linux] [--run]"""
import argparse
import os
import shutil
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lexer import tokenize, CraftError          # noqa: E402
from parser import parse, CONFLICTS             # noqa: E402
from semantic import analyze                    # noqa: E402
from tac_gen import generate, dump              # noqa: E402
from optimizer import optimize                  # noqa: E402
from codegen import generate_asm                # noqa: E402

DEFAULT_TARGET = 'win64' if os.name == 'nt' else 'linux'


def compile_source(src, outdir='build', target=DEFAULT_TARGET, build=True):
    """Returns a dict with each phase's printable output; 'error' = (phase, message) on failure."""
    os.makedirs(outdir, exist_ok=True)
    res = {'target': target}

    def save(key, filename, text):
        res[key] = text
        with open(os.path.join(outdir, filename), 'w', encoding='utf-8') as f:
            f.write(text + '\n')

    try:
        save('tokens', 'tokens.txt', tokenize(src)[1])                         # Phase 1
        ast, ast_text = parse(src)                                              # Phase 2
        save('ast', 'ast.txt', ast_text)
        report, types = analyze(ast)                                            # Phase 3
        save('semantic', 'semantic.txt', report)
        tac = generate(ast, types)                                              # Phase 4
        save('tac', 'out.tac', dump(tac))
        opt, opt_report = optimize(tac)                                         # Phase 5
        save('opt', 'out_opt.tac', dump(opt) + '\n\n' + opt_report)
        save('asm', 'out.asm', generate_asm(opt, target))                       # Phase 6
        if build:
            res['exe'] = assemble(outdir, target)
    except CraftError as e:
        res['error'] = (e.phase, f'{e.phase} error(s):\n' + str(e))
    return res


def find_tool(env, names, win_dirs=(r'C:\mingw64\bin', r'C:\msys64\ucrt64\bin', r'C:\msys64\mingw64\bin')):
    """Env override first, then the 64-bit MinGW folders (an old 32-bit gcc is often first on PATH), then PATH."""
    if os.environ.get(env): return os.environ[env]
    for d in (win_dirs if os.name == 'nt' else ()):
        for n in names:
            if os.path.isfile(os.path.join(d, n + '.exe')): return os.path.join(d, n + '.exe')
    for n in names:
        if shutil.which(n): return shutil.which(n)
    raise CraftError('Build', f"'{names[-1]}' was not found (set {env} to its full path)")


def assemble(outdir, target):
    win = target == 'win64'
    asm, obj = os.path.join(outdir, 'out.asm'), os.path.join(outdir, 'out.obj' if win else 'out.o')
    exe = os.path.join(outdir, 'out.exe' if win else 'out')
    nasm = find_tool('CRAFTC_NASM', ['nasm'])
    gcc = find_tool('CRAFTC_GCC', ['x86_64-w64-mingw32-gcc', 'gcc'] if win else ['gcc'])
    for cmd in ([nasm, '-f', 'win64' if win else 'elf64', asm, '-o', obj], [gcc, obj, '-o', exe]):
        try:
            p = subprocess.run(cmd, capture_output=True, text=True)
        except OSError as e:
            raise CraftError('Build', f'cannot run {cmd[0]}: {e}')
        if p.returncode:
            raise CraftError('Build', ' '.join(cmd) + '\n' + p.stderr)
    return exe


def run_exe(exe, timeout=10):
    """Runs the compiled program and returns (exit code, captured stdout)."""
    cmd = [os.path.abspath(exe)]
    if exe.endswith('.exe') and os.name != 'nt':        # testing a Windows build on Linux
        cmd.insert(0, shutil.which('wine64') or 'wine')
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return p.returncode, p.stdout.replace('\r\n', '\n')


def main():
    ap = argparse.ArgumentParser(description='CraftC compiler (.craft -> x86-64 NASM -> native executable)')
    ap.add_argument('source')
    ap.add_argument('-o', '--outdir', default='build')
    ap.add_argument('--target', choices=['win64', 'linux'], default=DEFAULT_TARGET)
    ap.add_argument('--no-build', action='store_true', help='stop after writing out.asm')
    ap.add_argument('--run', action='store_true', help='run the executable after building')
    args = ap.parse_args()
    with open(args.source, encoding='utf-8') as f:
        res = compile_source(f.read(), args.outdir, args.target, not args.no_build)
    if CONFLICTS:
        print('Grammar warnings:\n  ' + '\n  '.join(CONFLICTS))
    if 'error' in res:
        print(res['error'][1])
        sys.exit(1)
    for name, fn in [('Lexical', 'tokens.txt'), ('Syntax', 'ast.txt'), ('Semantic', 'semantic.txt'),
                     ('TAC', 'out.tac'), ('Optimized TAC', 'out_opt.tac'), ('Assembly', 'out.asm')]:
        print(f'  [ok] {name:<14} -> {os.path.join(args.outdir, fn)}')
    if 'exe' in res:
        print(f"  [ok] {'Build':<14} -> {res['exe']}")
        if args.run:
            code, out = run_exe(res['exe'])
            print('\n--- program output ---\n' + out + f'--- exit code {code} ---')


if __name__ == '__main__':
    main()
