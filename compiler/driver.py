"""CraftC driver: runs all six phases, writes every phase's output (x86-64 NASM + Minecraft 1.21.4
.mcfunction datapack), assembles and links native executable, and syncs datapack to local server.
Usage: python compiler/driver.py samples/zombie_fight.craft [-o build] [--target win64|linux|mcfunction|dual] [--run]"""
import argparse
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lexer import tokenize, CraftError          # noqa: E402
from parser import parse, CONFLICTS             # noqa: E402
from semantic import analyze                    # noqa: E402
from tac_gen import generate, dump              # noqa: E402
from optimizer import optimize                  # noqa: E402
from codegen import generate_asm                # noqa: E402
from mc_codegen import generate_mcfunction, write_datapack  # noqa: E402

DEFAULT_ASM_TARGET = 'win64' if os.name == 'nt' else 'linux'


def sync_datapack_to_server(pack_dir):
    """If mc_server/world exists, automatically copies craftc_pack into world/datapacks/craftc_pack."""
    world_dir = os.path.join(ROOT, 'mc_server', 'world')
    if os.path.isdir(world_dir):
        dest = os.path.join(world_dir, 'datapacks', 'craftc_pack')
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        shutil.copytree(pack_dir, dest)
        return dest
    return None


def compile_source(src, outdir='build', target='dual', build=True):
    """Returns a dict with each phase's printable output; 'error' = (phase, message) on failure."""
    os.makedirs(outdir, exist_ok=True)
    asm_target = 'linux' if target == 'linux' else DEFAULT_ASM_TARGET
    want_asm = target in ('win64', 'linux', 'dual', 'win64 + mcfunction')
    want_mcf = target in ('mcfunction', 'dual', 'win64 + mcfunction')
    res = {'target': target, 'asm_target': asm_target}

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

        # Always generate both previews so IDE tabs stay populated, while honoring build flags
        save('asm', 'out.asm', generate_asm(opt, asm_target))                   # Phase 6A
        pack_dir = os.path.join(outdir, 'craftc_pack')
        mc_files, mc_preview = generate_mcfunction(opt, types, pack_dir if want_mcf else None)  # Phase 6B
        save('mcf', 'out.mcfunction', mc_preview)
        if want_mcf:
            res['datapack'] = pack_dir
            synced = sync_datapack_to_server(pack_dir)
            if synced:
                res['server_datapack'] = synced

        if build and want_asm:
            res['exe'] = assemble(outdir, asm_target)
    except CraftError as e:
        res['error'] = (e.phase, f'{e.phase} error(s):\n' + str(e))
    return res


def find_tool(env, names, win_dirs=None):
    """Env override first, then repo-local tools/ + 64-bit MinGW/NASM folders, then PATH."""
    if os.environ.get(env):
        return os.environ[env]
    if win_dirs is None:
        local_app = os.environ.get('LOCALAPPDATA', '')
        win_dirs = (
            os.path.join(ROOT, 'tools', 'nasm'),
            r'C:\Program Files\NASM',
            os.path.join(local_app, 'bin', 'NASM') if local_app else '',
            r'C:\mingw64\bin',
            r'C:\msys64\ucrt64\bin',
            r'C:\msys64\mingw64\bin',
        )
    for d in (win_dirs if os.name == 'nt' else ()):
        if not d:
            continue
        for n in names:
            candidate = os.path.join(d, n + '.exe')
            if os.path.isfile(candidate):
                return candidate
    for n in names:
        found = shutil.which(n)
        if found:
            return found
    raise CraftError('Build', f"'{names[-1]}' was not found (run setup_toolchain.ps1 or set {env})")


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
    ap = argparse.ArgumentParser(description='CraftC compiler (.craft -> x86-64 NASM + Minecraft 1.21.4 Datapack)')
    ap.add_argument('source')
    ap.add_argument('-o', '--outdir', default='build')
    ap.add_argument('--target', choices=['win64', 'linux', 'mcfunction', 'dual'], default='dual')
    ap.add_argument('--no-build', action='store_true', help='stop after writing out.asm / out.mcfunction')
    ap.add_argument('--run', action='store_true', help='run the native executable after building')
    args = ap.parse_args()
    with open(args.source, encoding='utf-8') as f:
        res = compile_source(f.read(), args.outdir, args.target, not args.no_build)
    if CONFLICTS:
        print('Grammar warnings:\n  ' + '\n  '.join(CONFLICTS))
    if 'error' in res:
        print(res['error'][1])
        sys.exit(1)
    for name, fn in [('Lexical', 'tokens.txt'), ('Syntax', 'ast.txt'), ('Semantic', 'semantic.txt'),
                     ('TAC', 'out.tac'), ('Optimized TAC', 'out_opt.tac'), ('Assembly', 'out.asm'),
                     ('MCFunction', 'out.mcfunction')]:
        print(f'  [ok] {name:<14} -> {os.path.join(args.outdir, fn)}')
    if 'datapack' in res:
        print(f"  [ok] {'Datapack':<14} -> {res['datapack']}")
    if 'exe' in res:
        print(f"  [ok] {'Build':<14} -> {res['exe']}")
        if args.run:
            code, out = run_exe(res['exe'])
            print('\n--- program output ---\n' + out + f'--- exit code {code} ---')


if __name__ == '__main__':
    main()
