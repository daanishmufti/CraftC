"""CraftC Minecraft visualizer (FR-8).
Runs the compiled program, captures ALL of its output first (no live pipe -> no stdout buffering
issues), then replays each action tag as Vanilla commands over RCON with a fixed delay.
Usage: python minecraft/mc_bridge.py build/out.exe [--dry-run] [--test]"""
import argparse
import os
import subprocess
import sys
import time

AT = 'execute as @p at @p run '                        # run as / at the player (^ = player's facing)
ZOMBIE = 'minecraft:zombie ^ ^ ^5.5 {NoAI:1b,PersistenceRequired:1b}'   # ends 2.5 blocks ahead after 2 moves
RESPAWN = f'execute as @p at @p unless entity @e[type=zombie,distance=..10] run summon {ZOMBIE}'
HOSTILE = ['zombie', 'husk', 'drowned', 'zombie_villager', 'skeleton', 'stray', 'bogged', 'creeper',
           'spider', 'cave_spider', 'enderman', 'witch', 'slime', 'phantom']
SETUP = ['difficulty easy', 'gamemode survival @p',
         'gamerule spawn_monsters false', 'gamerule doMobSpawning false',   # 26.x / older name: no wild mobs
         'time set night']                                                   # night: the demo zombie can't burn
SETUP += [f'kill @e[type=minecraft:{m}]' for m in HOSTILE]                 # clear old mobs, even if you just died
SETUP += ['effect give @p minecraft:instant_health 1 10 true', 'effect give @p minecraft:saturation 1 20 true',
          AT + 'summon ' + ZOMBIE]
ACTIONS = {
    'MOVE': lambda n: [RESPAWN] + [AT + 'tp @s ^ ^ ^1.5'] * max(1, min(n, 10)),
    'HIT': lambda n: [RESPAWN, AT + 'particle minecraft:sweep_attack ^ ^1 ^2 0 0 0 0 1',
                      AT + f'damage @e[type=zombie,limit=1,sort=nearest] {n} minecraft:player_attack'],  # no attacker = no knockback
    'ZOMBIE_HIT': lambda n: [f'damage @p {n} minecraft:mob_attack'],
    'STAMINA': lambda n: ['effect give @p minecraft:hunger 2 35 true'],
    'EAT': lambda n: [AT + 'playsound minecraft:entity.generic.eat player @s',
                      'effect give @p minecraft:saturation 1 2 true', 'effect give @p minecraft:instant_health 1 0 true'],
}


def capture(exe):
    out = subprocess.run([os.path.abspath(exe)], capture_output=True, text=True, timeout=30).stdout
    return [line.split() for line in out.splitlines() if line.strip()]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('exe', nargs='?', default='build/out.exe')
    ap.add_argument('--host', default='localhost')
    ap.add_argument('--port', type=int, default=25575)
    ap.add_argument('--password', default='craftc123')
    ap.add_argument('--delay', type=float, default=0.8)
    ap.add_argument('--dry-run', action='store_true', help='print the RCON commands without Minecraft')
    ap.add_argument('--test', action='store_true', help='RCON smoke test: summon + hit one zombie')
    a = ap.parse_args()
    lines = [['MOVE', '1'], ['HIT', '5']] if a.test else capture(a.exe)
    print(f'Captured {len(lines)} output lines', flush=True)
    send, mcr = print, None
    if not a.dry_run:
        try:
            from mcrcon import MCRcon
            mcr = MCRcon(a.host, a.password, port=a.port)
            mcr.connect()
            send = mcr.command
        except ImportError:
            sys.exit('mcrcon is not installed: pip install mcrcon')
        except Exception as e:
            sys.exit(f'Cannot reach Minecraft RCON at {a.host}:{a.port} ({e}). '
                     'Is server.jar running with enable-rcon=true?')
    for cmd in SETUP: send(cmd)
    for parts in lines:
        n = int(parts[-1]) if parts[-1].lstrip('-').isdigit() else 0
        cmds = ACTIONS[parts[0]](n) if parts[0] in ACTIONS else [f'say CraftC> {" ".join(parts)}']
        print(f'{" ".join(parts):<14} -> {len(cmds)} RCON command(s)', flush=True)
        for cmd in cmds: send(cmd)
        time.sleep(0 if a.dry_run else a.delay)
    if mcr: mcr.disconnect()
    print('Replay finished.', flush=True)


if __name__ == '__main__':
    main()
