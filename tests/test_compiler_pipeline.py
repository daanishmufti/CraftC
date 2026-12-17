"""Automated end-to-end verification suite for CraftC (all 6 compiler phases, 5-pass optimizer,
x86-64 NASM + peephole native execution, Minecraft 1.21.4 .mcfunction datapack integrity, and RCON bridge)."""
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'compiler'))
from driver import compile_source, run_exe  # noqa: E402
from parser import CONFLICTS                # noqa: E402


class CraftCPipelineTests(unittest.TestCase):
    def test_zero_lalr_conflicts(self):
        self.assertEqual(CONFLICTS, [], f'Expected 0 LALR(1) conflicts, got: {CONFLICTS}')

    def test_small_example_compile_and_execute(self):
        src_path = os.path.join(ROOT, 'samples', 'small_example.craft')
        with open(src_path, encoding='utf-8') as f:
            src = f.read()
        with tempfile.TemporaryDirectory() as tmp:
            res = compile_source(src, outdir=tmp, target='dual', build=True)
            self.assertNotIn('error', res, res.get('error'))
            self.assertIn('exe', res)
            rc, out = run_exe(res['exe'])
            self.assertEqual(rc, 0)
            lines = [l.strip() for l in out.splitlines() if l.strip()]
            self.assertEqual(lines, ['13', 'HIT 8', 'HIT 8', '15'])

    def test_zombie_fight_compile_execute_and_datapack(self):
        src_path = os.path.join(ROOT, 'samples', 'zombie_fight.craft')
        with open(src_path, encoding='utf-8') as f:
            src = f.read()
        with tempfile.TemporaryDirectory() as tmp:
            res = compile_source(src, outdir=tmp, target='dual', build=True)
            self.assertNotIn('error', res, res.get('error'))
            # Verify 5-pass optimizer exercised folding, strength reduction, and DCE
            self.assertIn('Strength reduction:', res['opt'])
            self.assertIn('<< 1', res['opt'])
            self.assertNotIn('unused', res['asm'])
            self.assertIn('Peephole pass:', res['asm'])
            self.assertIn('call fflush', res['asm'])

            # Execute native x86-64 binary and verify wave combat trace
            rc, out = run_exe(res['exe'])
            self.assertEqual(rc, 0)
            lines = [l.strip() for l in out.splitlines() if l.strip()]
            self.assertIn('HIT 6', lines)   # Wave 1 sword damage = 4 + 1*2 = 6
            self.assertIn('HIT 8', lines)   # Wave 2 upgraded sword damage = 4 + 2*2 = 8
            self.assertIn('EAT 1', lines)
            # Final two lines: Steve final HP (9) and p.food/2 - -1 = 8/2 + 1 = 5
            self.assertEqual(lines[-2:], ['9', '5'])

            # Verify Minecraft 1.21.4 datapack structure and internal function links
            pack_dir = res['datapack']
            mcmeta_path = os.path.join(pack_dir, 'pack.mcmeta')
            self.assertTrue(os.path.isfile(mcmeta_path))
            with open(mcmeta_path, encoding='utf-8') as f:
                meta = json.load(f)
            self.assertEqual(meta['pack']['pack_format'], 61)

            fn_dir = os.path.join(pack_dir, 'data', 'craftc', 'function')
            fn_files = os.listdir(fn_dir)
            self.assertIn('main.mcfunction', fn_files)
            available = {fn[:-len('.mcfunction')] for fn in fn_files if fn.endswith('.mcfunction')}
            for fn in fn_files:
                self.assertEqual(fn, fn.lower(), f'Datapack filename must be lowercase in MC 1.21.4: {fn}')
                with open(os.path.join(fn_dir, fn), encoding='utf-8') as f:
                    content = f.read()
                for ref in re.findall(r'function craftc:([a-z0-9_]+)', content):
                    self.assertIn(ref, available, f'Dangling function reference craftc:{ref} in {fn}')

    def test_optimizer_passes_and_signed_negative_shift_division(self):
        src = """
        craft compute(int a, int b) {
            int z1 = a + 0;
            int z2 = z1 * 1;
            int s1 = (z2 + b) * 4;
            int s2 = (b + z2) * 4;   // commutative CSE match with s1!
            int same = a - a;        // algebraic -> 0
            drop (s1 + s2) / 8 + same;
        }
        craft main() {
            int neg1 = -7;
            int neg2 = -8;
            int pos1 = 9;
            say(neg1 / 2);           // -3 (truncation toward zero)
            say(neg2 / 4);           // -2
            say(pos1 / 2);           // 4
            say(compute(3, 5));      // ((8*4) + (8*4)) / 8 = 64 / 8 = 8
            drop 0;
        }
        """
        with tempfile.TemporaryDirectory() as tmp:
            res = compile_source(src, outdir=tmp, target='win64', build=True)
            self.assertNotIn('error', res, res.get('error'))
            rc, out = run_exe(res['exe'])
            self.assertEqual(rc, 0)
            self.assertEqual([l.strip() for l in out.splitlines() if l.strip()], ['-3', '-2', '4', '8'])

    def test_error_diagnostics(self):
        for fname, expected_phase, min_lines in [
            ('lex_error.craft', 'Lexical', 3),
            ('syntax_error.craft', 'Syntax', 1),
            ('error_tests.craft', 'Semantic', 15),
        ]:
            with open(os.path.join(ROOT, 'samples', fname), encoding='utf-8') as f:
                src = f.read()
            with tempfile.TemporaryDirectory() as tmp:
                res = compile_source(src, outdir=tmp, build=False)
                self.assertIn('error', res, f'Expected {expected_phase} error for {fname}')
                phase, msg = res['error']
                self.assertEqual(phase, expected_phase)
                err_lines = [l for l in msg.splitlines() if l.startswith('Line ')]
                self.assertGreaterEqual(len(err_lines), min_lines, msg)

    def test_mc_bridge_dry_run(self):
        src_path = os.path.join(ROOT, 'samples', 'zombie_fight.craft')
        with open(src_path, encoding='utf-8') as f:
            src = f.read()
        with tempfile.TemporaryDirectory() as tmp:
            res = compile_source(src, outdir=tmp, target='win64', build=True)
            bridge = os.path.join(ROOT, 'minecraft', 'mc_bridge.py')
            p = subprocess.run([sys.executable, bridge, res['exe'], '--dry-run'],
                               capture_output=True, text=True, timeout=20)
            self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
            self.assertIn('minecraft:stone_bricks', p.stdout)
            self.assertIn('bossbar add craftc:steve_hp', p.stdout)
            self.assertIn('enchant @p minecraft:sharpness 1', p.stdout)
            self.assertIn('WAVE 2 CLEARED!', p.stdout)
            self.assertIn('[DONE] Replay finished:', p.stdout)


if __name__ == '__main__':
    unittest.main(verbosity=2)
