"""CraftC Live Visual Minecraft Bridge (Minecraft 1.21.4 + TLauncher ready).
Streams live unbuffered actions from the compiled x86-64 executable (or triggers the compiled
.mcfunction datapack directly) over RCON, generating a torch-lit obsidian/stone-brick arena,
synchronizing live Steve/Zombie BossBars, displaying [CraftC] /tellraw command telemetry, and
presenting an in-game victory banner.

Usage:
  python minecraft/mc_bridge.py build/out.exe
  python minecraft/mc_bridge.py --datapack
  python minecraft/mc_bridge.py build/out.exe --dry-run
  python minecraft/mc_bridge.py --test"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from rcon_client import RconClient, RconError  # noqa: E402

AT = 'execute as @p at @p rotated ~ 0 run '
ZOMBIE = 'minecraft:zombie ^ ^1 ^5.5 {NoAI:1b,PersistenceRequired:1b}'
RESPAWN = f'execute as @p at @p rotated ~ 0 unless entity @e[type=zombie,distance=..12] run summon {ZOMBIE}'
HOSTILE = ['zombie', 'husk', 'drowned', 'zombie_villager', 'skeleton', 'stray', 'bogged', 'creeper',
           'spider', 'cave_spider', 'enderman', 'witch', 'slime', 'phantom']


def tellraw_cmd(text, color='white'):
    payload = [{"text": "[CraftC] ", "color": "green"}, {"text": text, "color": color}]
    return 'tellraw @a ' + json.dumps(payload, separators=(',', ':'))


def build_setup_commands(build_arena=True):
    cmds = [
        'difficulty easy',
        'gamemode survival @p',
        'gamerule doMobSpawning false',
        'gamerule sendCommandFeedback false',
        'time set night',
    ]
    cmds += [f'kill @e[type=minecraft:{m}]' for m in HOSTILE]
    cmds.append('kill @e[type=minecraft:item]')
    if build_arena:
        cmds += [
            'execute at @p run fill ~-11 ~-1 ~-11 ~11 ~-1 ~11 minecraft:stone_bricks',
            'execute at @p run fill ~-10 ~ ~-10 ~10 ~5 ~10 minecraft:air',
            'execute at @p run fill ~-11 ~ ~-11 ~11 ~2 ~-11 minecraft:obsidian',
            'execute at @p run fill ~-11 ~ ~11 ~11 ~2 ~11 minecraft:obsidian',
            'execute at @p run fill ~-11 ~ ~-11 ~-11 ~2 ~11 minecraft:obsidian',
            'execute at @p run fill ~11 ~ ~-11 ~11 ~2 ~11 minecraft:obsidian',
            'execute at @p run fill ~-11 ~3 ~-11 ~11 ~3 ~-11 minecraft:stone_brick_slab',
            'execute at @p run fill ~-11 ~3 ~11 ~11 ~3 ~11 minecraft:stone_brick_slab',
            'execute at @p run fill ~-11 ~3 ~-11 ~-11 ~3 ~11 minecraft:stone_brick_slab',
            'execute at @p run fill ~11 ~3 ~-11 ~11 ~3 ~11 minecraft:stone_brick_slab',
            'execute at @p run setblock ~-10 ~1 ~-10 minecraft:torch',
            'execute at @p run setblock ~10 ~1 ~-10 minecraft:torch',
            'execute at @p run setblock ~-10 ~1 ~10 minecraft:torch',
            'execute at @p run setblock ~10 ~1 ~10 minecraft:torch',
            'execute at @p run setblock ~ ~1 ~-10 minecraft:torch',
            'execute at @p run setblock ~ ~1 ~10 minecraft:torch',
            'execute at @p run setblock ~-10 ~1 ~ minecraft:torch',
            'execute at @p run setblock ~10 ~1 ~ minecraft:torch',
        ]
    cmds += [
        'execute as @p at @p rotated ~ 0 run tp @s ~ ~1 ~ ~ 0',
        'item replace entity @p hotbar.0 with minecraft:iron_sword',
        'item replace entity @p hotbar.1 with minecraft:cooked_beef 16',
        'effect give @p minecraft:instant_health 1 10 true',
        'effect give @p minecraft:saturation 1 20 true',
        'bossbar remove craftc:steve_hp',
        'bossbar remove craftc:zombie_hp',
        'bossbar add craftc:steve_hp {"text":"CraftC | Steve HP: 20/20 | Wave 1/2","color":"green"}',
        'bossbar set craftc:steve_hp max 20',
        'bossbar set craftc:steve_hp value 20',
        'bossbar set craftc:steve_hp color green',
        'bossbar set craftc:steve_hp players @a',
        'bossbar add craftc:zombie_hp {"text":"Wave 1 Zombie HP: 20/20","color":"red"}',
        'bossbar set craftc:zombie_hp max 20',
        'bossbar set craftc:zombie_hp value 20',
        'bossbar set craftc:zombie_hp color red',
        'bossbar set craftc:zombie_hp players @a',
        AT + 'summon ' + ZOMBIE,
        tellraw_cmd('Arena initialized & compiled CraftC stream started', 'aqua'),
    ]
    return cmds


class VisualState:
    """Tracks live Steve/Zombie HP, Wave progression, and Sword Upgrade cues for BossBar HUDs."""
    def __init__(self):
        self.steve_hp = 20
        self.zombie_hp = 20
        self.wave = 1
        self.kills = 0
        self.first_hit_dmg = None
        self.sword_upgraded = False

    def steve_bar_cmds(self):
        name = json.dumps({"text": f"CraftC | Steve HP: {self.steve_hp}/20 | Wave {self.wave}/2", "color": "green"})
        return [
            f'bossbar set craftc:steve_hp name {name}',
            f'bossbar set craftc:steve_hp value {max(0, min(20, self.steve_hp))}',
        ]

    def zombie_bar_cmds(self):
        name = json.dumps({"text": f"Wave {self.wave} Zombie HP: {self.zombie_hp}/20", "color": "red"})
        return [
            f'bossbar set craftc:zombie_hp name {name}',
            f'bossbar set craftc:zombie_hp value {max(0, min(20, self.zombie_hp))}',
        ]

    def translate(self, parts):
        tag = parts[0]
        n = int(parts[-1]) if parts[-1].lstrip('-').isdigit() else 0
        cmds = []

        if tag == 'MOVE':
            if self.zombie_hp <= 0:
                self.wave += 1
                self.zombie_hp = 20
                # Step back into open center and lift 1 block into the air so player never clips floor/wall
                cmds.append(AT + 'tp @s ^ ^1 ^-3.0')
                cmds += self.steve_bar_cmds() + self.zombie_bar_cmds()
            steps = max(1, min(n, 10))
            cmds.append(RESPAWN)
            cmds += [AT + 'tp @s ^ ^0.25 ^1.5'] * steps
            cmds.append(tellraw_cmd(f'> MOVE {n} -> tp @s ^ ^0.25 ^1.5'))
            return cmds

        if tag == 'HIT':
            if self.zombie_hp <= 0:
                self.wave = max(self.wave, 2)
                self.zombie_hp = 20
            if self.first_hit_dmg is None:
                self.first_hit_dmg = n
            elif n > self.first_hit_dmg and not self.sword_upgraded:
                self.sword_upgraded = True
                cmds.append('enchant @p minecraft:sharpness 1')
                cmds.append(AT + 'playsound minecraft:block.anvil.use player @s')
                cmds.append(tellraw_cmd(f'> Sword Upgraded! Damage boosted to {n}', 'gold'))

            self.zombie_hp = max(0, self.zombie_hp - max(0, n))
            cmds += [
                RESPAWN,
                AT + 'particle minecraft:sweep_attack ^ ^1 ^2 0 0 0 0 1',
                AT + 'particle minecraft:damage_indicator ^ ^1.2 ^2 0.2 0.2 0.2 0.1 4',
                AT + f'damage @e[type=zombie,limit=1,sort=nearest] {n} minecraft:player_attack',
            ]
            cmds += self.zombie_bar_cmds()
            cmds.append(tellraw_cmd(f'> HIT {n} -> damage zombie {n}'))
            if self.zombie_hp == 0:
                self.kills += 1
                cmds.append('kill @e[type=minecraft:zombie,distance=..12]')
                cmds.append(AT + 'particle minecraft:poof ^ ^1 ^2.2 0.3 0.5 0.3 0.02 18')
                cmds.append(AT + 'summon minecraft:experience_orb ^ ^0.5 ^2.2 {Value:5}')
                cmds.append(AT + 'playsound minecraft:entity.experience_orb.pickup player @s')
            return cmds

        if tag == 'ZOMBIE_HIT':
            self.steve_hp = max(1, self.steve_hp - max(0, n))
            cmds.append(f'damage @p {n} minecraft:mob_attack')
            cmds += self.steve_bar_cmds()
            cmds.append(tellraw_cmd(f'> ZOMBIE_HIT {n} -> damage @p {n}', 'red'))
            return cmds

        if tag == 'STAMINA':
            cmds.append('effect give @p minecraft:hunger 2 35 true')
            return cmds

        if tag == 'EAT':
            self.steve_hp = min(20, self.steve_hp + 4)
            cmds += [
                AT + 'playsound minecraft:entity.generic.eat player @s',
                AT + 'particle minecraft:heart ^ ^1.5 ^0.6 0.4 0.3 0.4 0 6',
                'effect give @p minecraft:saturation 1 2 true',
                'effect give @p minecraft:instant_health 1 0 true',
            ]
            cmds += self.steve_bar_cmds()
            cmds.append(tellraw_cmd('> EAT -> saturation + heal', 'aqua'))
            return cmds

        # Default: numeric/text output from `say(expr)`
        raw = ' '.join(parts)
        cmds.append(tellraw_cmd(f'> SAY: {raw}', 'yellow'))
        return cmds

    def finish_cmds(self, exit_code):
        banner = f'WAVE {self.wave} CLEARED!' if self.kills > 0 else 'PROGRAM COMPLETE!'
        title_json = json.dumps({"text": banner, "color": "green", "bold": True})
        sub_json = json.dumps({
            "text": f"Kills: {self.kills} | Final HP: {self.steve_hp} | Exit Code: {exit_code}",
            "color": "gold"
        })
        return [
            'title @a times 10 80 20',
            f'title @a title {title_json}',
            f'title @a subtitle {sub_json}',
            tellraw_cmd(f'> Program finished (exit {exit_code})', 'green'),
        ]


def iter_live_exe(exe):
    """Streams lines live from out.exe as they are flushed, returning exit code at completion."""
    proc = subprocess.Popen(
        [os.path.abspath(exe)],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    for line in proc.stdout:
        s = line.strip()
        if s:
            yield s.split()
    proc.wait(timeout=30)
    return proc.returncode


def deploy_and_run_datapack(rcon, pack_src):
    world_dp = os.path.join(ROOT, 'mc_server', 'world', 'datapacks', 'craftc_pack')
    if os.path.isdir(os.path.join(ROOT, 'mc_server', 'world')) and os.path.isdir(pack_src):
        os.makedirs(os.path.dirname(world_dp), exist_ok=True)
        if os.path.isdir(world_dp):
            shutil.rmtree(world_dp)
        shutil.copytree(pack_src, world_dp)
        print(f'[OK] Synced datapack -> {world_dp}', flush=True)
    print('[OK] Reloading server datapacks (/reload)...', flush=True)
    rcon.command('reload')
    time.sleep(0.5)
    resp = rcon.command('function craftc:main')
    print(f'[OK] Executed /function craftc:main -> {resp or "success"}', flush=True)


def main():
    ap = argparse.ArgumentParser(description='CraftC Live Visual Bridge (Stream & Datapack Modes)')
    ap.add_argument('exe', nargs='?', default=os.path.join(ROOT, 'build', 'out.exe'))
    ap.add_argument('--host', default='localhost')
    ap.add_argument('--port', type=int, default=25575)
    ap.add_argument('--password', default='craftc123')
    ap.add_argument('--delay', type=float, default=0.65)
    ap.add_argument('--no-arena', action='store_true', help='skip building the stone-brick/obsidian arena')
    ap.add_argument('--datapack', action='store_true', help='deploy and run compiled craftc:main datapack natively')
    ap.add_argument('--dry-run', action='store_true', help='print RCON commands without connecting to Minecraft')
    ap.add_argument('--test', action='store_true', help='RCON smoke test: summon + hit one zombie')
    a = ap.parse_args()

    print('CraftC Live Visual Bridge (Stream Mode)', flush=True)
    rcon = None
    send = print

    if not a.dry_run:
        t0 = time.perf_counter()
        try:
            rcon = RconClient(a.host, a.password, port=a.port)
            rcon.connect()
            ms = (time.perf_counter() - t0) * 1000.0
            print(f'[OK] Connected to RCON {a.host}:{a.port} ({ms:.1f}ms)', flush=True)
            send = rcon.command
        except (RconError, OSError) as e:
            sys.exit(f'Cannot reach Minecraft RCON at {a.host}:{a.port} ({e}).\n'
                     'Start the local 1.21.4 server first (click "Start MC Server" or run mc_server/start_server.bat).')

    try:
        if a.datapack:
            pack_dir = os.path.join(ROOT, 'build', 'craftc_pack')
            if a.dry_run:
                print(f'[DRY-RUN] reload + function craftc:main from {pack_dir}')
            else:
                deploy_and_run_datapack(rcon, pack_dir)
            return

        for cmd in build_setup_commands(build_arena=not a.no_arena):
            send(cmd)

        state = VisualState()
        actions_count = 0
        exit_code = 0

        if a.test:
            stream = [['MOVE', '1'], ['HIT', '6']]
            for parts in stream:
                cmds = state.translate(parts)
                print(f'{" ".join(parts):<14} -> {len(cmds)} RCON cmds  [OK]', flush=True)
                for cmd in cmds:
                    send(cmd)
                actions_count += 1
                time.sleep(0 if a.dry_run else a.delay)
        else:
            proc = subprocess.Popen(
                [os.path.abspath(a.exe)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
            for raw_line in proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                parts = line.split()
                cmds = state.translate(parts)
                label = ' '.join(parts) if parts[0] in ('MOVE', 'HIT', 'ZOMBIE_HIT', 'STAMINA', 'EAT') else f'SAY {line}'
                suffix = 'cmd ' if len(cmds) == 1 else 'cmds'
                print(f'{label:<14} -> {len(cmds)} RCON {suffix}  [OK]', flush=True)
                for cmd in cmds:
                    send(cmd)
                actions_count += 1
                time.sleep(0 if a.dry_run else a.delay)
            exit_code = proc.wait(timeout=15)

        for cmd in state.finish_cmds(exit_code):
            send(cmd)
        print(f'\n[DONE] Replay finished: {actions_count} actions, 0 errors (exit code {exit_code}).', flush=True)
    finally:
        if rcon:
            rcon.disconnect()


if __name__ == '__main__':
    main()
