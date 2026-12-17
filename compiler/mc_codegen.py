"""Phase 6B - Native Minecraft 1.21.4 Datapack (.mcfunction) Code Generator.
Compiles optimized Three-Address Code (TAC) quadruples directly into a hot-reloadable
Minecraft 1.21.4 Datapack (craftc_pack/data/craftc/function/*.mcfunction).
  - Variables & registers -> Scoreboard objective `craftc_vars`
  - Structs & entities    -> Flattened slots + `#self$k` field marshaling across method calls
  - 1-D arrays            -> Bounded scoreboard index dispatch (`execute if score ... matches k`)
  - Control flow (CFG)    -> Basic-block partitioning with `return run function` tail dispatch
  - Actions & `say()`     -> Native `/tp`, `/particle`, `/damage`, `/playsound`, `/bossbar`, `/tellraw`"""
import json
import os
import shutil
from optimizer import is_num

CMP_MAP = {'<': '<', '>': '>', '<=': '<=', '>=': '>=', '==': '=', '!=': '!='}
HOSTILE = ['zombie', 'husk', 'drowned', 'zombie_villager', 'skeleton', 'stray', 'bogged', 'creeper',
           'spider', 'cave_spider', 'enderman', 'witch', 'slime', 'phantom']


class MCCodeGen:
    def __init__(self, code, types=None):
        self.code = code
        self.types = types or {}
        self.globals = {}       # name -> ('scalar', init) | ('array', size)
        self.constants = {0, 1}
        self.files = {}         # rel_func_name (without .mcfunction) -> list[str]
        self.instances = {}     # (fn_name, obj_prefix) -> (inst_id, etype, [field_slots])
        self.next_inst_id = 1

    def const_slot(self, val):
        v = int(val)
        self.constants.add(v)
        return f'#c_neg{abs(v)}' if v < 0 else f'#c_{v}'

    def fn_slug(self, fn_name):
        return 'fn_' + fn_name.lower()

    def register_instances(self, fn_name, fn_code):
        """Identifies entity instances referenced via `& obj__field0` for self[k] marshaling."""
        local_vars = {q[1] for q in fn_code if q[0] == 'var'}
        for q in fn_code:
            if q[0] == '&' and '__' in q[1]:
                obj, first_field = q[1].split('__', 1)
                if (fn_name, obj) in self.instances:
                    continue
                for tname, tinfo in self.types.items():
                    if tinfo['fields'] and tinfo['fields'][0] == first_field:
                        is_local = q[1] in local_vars
                        slots = [(f'{fn_name}${obj}__{f}' if is_local else f'G${obj}__{f}')
                                 for f in tinfo['fields']]
                        self.instances[(fn_name, obj)] = (self.next_inst_id, tname, slots)
                        self.next_inst_id += 1
                        break

    def compile(self):
        # 1) Separate globals and functions
        funcs, cur_fn, cur_code = [], None, []
        for q in self.code:
            if q[0] == 'global':
                self.globals[q[1]] = ('scalar', int(q[3]) if is_num(q[3]) else 0)
            elif q[0] == 'garray':
                self.globals[q[1]] = ('array', int(q[2]))
            elif q[0] == 'func':
                if cur_fn is not None:
                    funcs.append((cur_fn, cur_code))
                cur_fn, cur_code = q[1], [q]
            else:
                cur_code.append(q)
        if cur_fn is not None:
            funcs.append((cur_fn, cur_code))

        for fn_name, fn_code in funcs:
            self.register_instances(fn_name, fn_code)
        for fn_name, fn_code in funcs:
            self.compile_function(fn_name, fn_code)

        self.build_setup_and_entry()
        return self.files, self.render_preview()

    def slot(self, fn_name, locals_set, x):
        if x in locals_set:
            return f'{fn_name}${x}'
        if x in self.globals:
            return f'G${x}'
        return f'{fn_name}${x}'

    def load_to(self, out, dst, src, fn_name, locals_set):
        if is_num(src):
            out.append(f'scoreboard players set {dst} craftc_vars {int(src)}')
        else:
            s = self.slot(fn_name, locals_set, src)
            if s != dst:
                out.append(f'scoreboard players operation {dst} craftc_vars = {s} craftc_vars')

    def operand_slot(self, out, x, tmp_reg, fn_name, locals_set):
        if is_num(x):
            return self.const_slot(x)
        return self.slot(fn_name, locals_set, x)

    def compile_function(self, fn_name, fn_code):
        slug = self.fn_slug(fn_name)
        formals = [q[1] for q in fn_code if q[0] == 'formal']
        local_arrays = {q[1]: int(q[2]) for q in fn_code if q[0] == 'arr'}
        locals_set = ({q[1] for q in fn_code if q[0] in ('var', 'formal')}
                      | {q[3] for q in fn_code if q[0] not in ('label', 'goto', 'ifFalse', '[]=', 'func', 'var', 'arr', 'formal')
                         and q[3] and not is_num(q[3]) and q[3] not in self.globals})

        body = [q for q in fn_code if q[0] not in ('func', 'formal', 'var', 'arr')]
        if not body:
            body = [('ret', '0', '', '')]

        # Partition into basic blocks
        leaders = {0}
        label_idx = {}
        for i, q in enumerate(body):
            if q[0] == 'label':
                label_idx[q[3]] = i
                leaders.add(i)
            elif q[0] in ('ifFalse', 'goto', 'ret') and i + 1 < len(body):
                leaders.add(i + 1)
        for q in body:
            if q[0] in ('ifFalse', 'goto') and q[3] in label_idx:
                leaders.add(label_idx[q[3]])

        sorted_leaders = sorted(leaders)
        idx_to_block = {start: bi for bi, start in enumerate(sorted_leaders)}
        label_to_block = {lbl: idx_to_block[i] for lbl, i in label_idx.items()}

        # Entry wrapper: initializes formal params from #arg0..#argN and zeros local scalars
        entry_lines = [f'# CraftC compiled function: {fn_name} ({len(formals)} params)']
        for idx, p in enumerate(formals):
            entry_lines.append(f'scoreboard players operation {fn_name}${p} craftc_vars = #arg{idx} craftc_vars')
        for q in fn_code:
            if q[0] == 'var':
                entry_lines.append(f'scoreboard players set {fn_name}${q[1]} craftc_vars 0')
            elif q[0] == 'arr':
                for k in range(int(q[2])):
                    entry_lines.append(f'scoreboard players set {fn_name}${q[1]}${k} craftc_vars 0')
        entry_lines.append(f'return run function craftc:{slug}_b0')
        self.files[slug] = entry_lines

        pending_params = []
        for bi, start in enumerate(sorted_leaders):
            end = sorted_leaders[bi + 1] if bi + 1 < len(sorted_leaders) else len(body)
            chunk = body[start:end]
            out = [f'# Basic block B{bi} of {fn_name}']
            terminated = False

            for q in chunk:
                op, a, b, r = q
                if op == 'label':
                    out.append(f'# label {r}:')
                elif op == '=':
                    dst = self.slot(fn_name, locals_set, r)
                    self.load_to(out, dst, a, fn_name, locals_set)
                elif op in ('+', '-', '*', '/'):
                    dst = self.slot(fn_name, locals_set, r)
                    self.load_to(out, dst, a, fn_name, locals_set)
                    if op in ('+', '-') and is_num(b):
                        v = int(b)
                        mc_op = ('add' if v >= 0 else 'remove') if op == '+' else ('remove' if v >= 0 else 'add')
                        if v != 0:
                            out.append(f'scoreboard players {mc_op} {dst} craftc_vars {abs(v)}')
                    else:
                        rhs = self.operand_slot(out, b, '#rhs', fn_name, locals_set)
                        mc_op = {'+': '+=', '-': '-=', '*': '*=', '/': '/='}[op]
                        out.append(f'scoreboard players operation {dst} craftc_vars {mc_op} {rhs} craftc_vars')
                elif op in ('<<', '>>'):
                    dst = self.slot(fn_name, locals_set, r)
                    self.load_to(out, dst, a, fn_name, locals_set)
                    factor = self.const_slot(1 << int(b))
                    mc_op = '*=' if op == '<<' else '/='
                    out.append(f'scoreboard players operation {dst} craftc_vars {mc_op} {factor} craftc_vars')
                elif op in CMP_MAP:
                    dst = self.slot(fn_name, locals_set, r)
                    lhs = self.operand_slot(out, a, '#lhs', fn_name, locals_set)
                    rhs = self.operand_slot(out, b, '#rhs', fn_name, locals_set)
                    if op == '!=':
                        out.append(f'scoreboard players set {dst} craftc_vars 1')
                        out.append(f'execute if score {lhs} craftc_vars = {rhs} craftc_vars run scoreboard players set {dst} craftc_vars 0')
                    else:
                        out.append(f'scoreboard players set {dst} craftc_vars 0')
                        out.append(f'execute if score {lhs} craftc_vars {CMP_MAP[op]} {rhs} craftc_vars run scoreboard players set {dst} craftc_vars 1')
                elif op == '=[]':
                    dst = self.slot(fn_name, locals_set, r)
                    if a == 'self':
                        out.append(f'scoreboard players operation {dst} craftc_vars = #self${int(b)} craftc_vars')
                    else:
                        prefix, size = self.array_meta(fn_name, local_arrays, a)
                        if is_num(b):
                            out.append(f'scoreboard players operation {dst} craftc_vars = {prefix}${int(b)} craftc_vars')
                        else:
                            idx_s = self.slot(fn_name, locals_set, b)
                            for k in range(size):
                                out.append(f'execute if score {idx_s} craftc_vars matches {k} run scoreboard players operation {dst} craftc_vars = {prefix}${k} craftc_vars')
                elif op == '[]=':
                    if r == 'self':
                        self.load_to(out, f'#self${int(a)}', b, fn_name, locals_set)
                    else:
                        prefix, size = self.array_meta(fn_name, local_arrays, r)
                        if is_num(a):
                            self.load_to(out, f'{prefix}${int(a)}', b, fn_name, locals_set)
                        else:
                            idx_s = self.slot(fn_name, locals_set, a)
                            val_s = self.operand_slot(out, b, '#arrval', fn_name, locals_set)
                            for k in range(size):
                                out.append(f'execute if score {idx_s} craftc_vars matches {k} run scoreboard players operation {prefix}${k} craftc_vars = {val_s} craftc_vars')
                elif op == '&':
                    dst = self.slot(fn_name, locals_set, r)
                    obj = a.split('__', 1)[0]
                    inst_id = self.instances.get((fn_name, obj), (0,))[0]
                    out.append(f'scoreboard players set {dst} craftc_vars {inst_id}')
                elif op == 'param':
                    pending_params.append(a)
                elif op == 'call':
                    for pi, pval in enumerate(pending_params):
                        self.load_to(out, f'#arg{pi}', pval, fn_name, locals_set)
                    is_method = '__' in a
                    owner_type = a.split('__', 1)[0] if is_method else None
                    matching_insts = [info for info in self.instances.values() if info[1] == owner_type] if is_method else []
                    for inst_id, _, fslots in matching_insts:
                        for fi, fslot in enumerate(fslots):
                            out.append(f'execute if score #arg0 craftc_vars matches {inst_id} run scoreboard players operation #self${fi} craftc_vars = {fslot} craftc_vars')
                    # Save #arg0 across call so post-call writeback knows which instance was mutated
                    if matching_insts:
                        out.append(f'scoreboard players operation {fn_name}$#this craftc_vars = #arg0 craftc_vars')
                    out.append(f'function craftc:{self.fn_slug(a)}')
                    for inst_id, _, fslots in matching_insts:
                        for fi, fslot in enumerate(fslots):
                            out.append(f'execute if score {fn_name}$#this craftc_vars matches {inst_id} run scoreboard players operation {fslot} craftc_vars = #self${fi} craftc_vars')
                    if r:
                        dst = self.slot(fn_name, locals_set, r)
                        out.append(f'scoreboard players operation {dst} craftc_vars = #ret craftc_vars')
                    pending_params = []
                elif op == 'print':
                    self.emit_say(out, a, fn_name, locals_set)
                elif op == 'action':
                    self.emit_action(out, a, b, fn_name, locals_set)
                elif op == 'ifFalse':
                    cond_s = self.operand_slot(out, a, '#cond', fn_name, locals_set)
                    tgt_b = label_to_block[r]
                    out.append(f'execute if score {cond_s} craftc_vars matches 0 run return run function craftc:{slug}_b{tgt_b}')
                    if bi + 1 < len(sorted_leaders):
                        out.append(f'return run function craftc:{slug}_b{bi + 1}')
                    terminated = True
                elif op == 'goto':
                    tgt_b = label_to_block[r]
                    out.append(f'return run function craftc:{slug}_b{tgt_b}')
                    terminated = True
                elif op == 'ret':
                    self.load_to(out, '#ret', a, fn_name, locals_set)
                    out.append('return 1')
                    terminated = True

            if not terminated and bi + 1 < len(sorted_leaders):
                out.append(f'return run function craftc:{slug}_b{bi + 1}')
            self.files[f'{slug}_b{bi}'] = out

    def array_meta(self, fn_name, local_arrays, name):
        if name in local_arrays:
            return f'{fn_name}${name}', local_arrays[name]
        return f'G${name}', self.globals.get(name, ('array', 1))[1]

    def emit_say(self, out, val, fn_name, locals_set):
        if is_num(val):
            msg = [{"text": "[CraftC] ", "color": "green"}, {"text": f"> SAY: {int(val)}", "color": "white"}]
        else:
            s = self.slot(fn_name, locals_set, val)
            msg = [{"text": "[CraftC] ", "color": "green"}, {"text": "> SAY: ", "color": "white"},
                   {"score": {"name": s, "objective": "craftc_vars"}, "color": "yellow"}]
        out.append('tellraw @a ' + json.dumps(msg, separators=(',', ':')))

    def emit_action(self, out, tag, val, fn_name, locals_set):
        at = 'execute as @p at @p rotated ~ 0 run '
        respawn = f'{at}execute unless entity @e[type=zombie,distance=..12] run summon minecraft:zombie ^ ^1 ^5.5 {{NoAI:1b,PersistenceRequired:1b}}'
        if tag == 'MOVE':
            steps = max(1, min(int(val), 10)) if is_num(val) else 1
            out.append(respawn)
            for _ in range(steps):
                out.append(at + 'tp @s ^ ^0.25 ^1.5')
            out.append('tellraw @a [{"text":"[CraftC] ","color":"green"},{"text":"> MOVE 1 -> tp @s ^ ^0.25 ^1.5","color":"white"}]')
        elif tag == 'HIT':
            dmg = int(val) if is_num(val) else 6
            out.append(respawn)
            out.append(at + 'particle minecraft:sweep_attack ^ ^1 ^2 0 0 0 0 1')
            out.append(at + f'damage @e[type=zombie,limit=1,sort=nearest] {dmg} minecraft:player_attack')
            if is_num(val):
                out.append(f'tellraw @a [{{"text":"[CraftC] ","color":"green"}},{{"text":"> HIT {dmg} -> damage zombie {dmg}","color":"white"}}]')
            else:
                s = self.slot(fn_name, locals_set, val)
                out.append('tellraw @a ' + json.dumps([
                    {"text": "[CraftC] ", "color": "green"},
                    {"text": "> HIT ", "color": "white"},
                    {"score": {"name": s, "objective": "craftc_vars"}, "color": "gold"},
                    {"text": " -> damage nearest zombie", "color": "white"},
                ], separators=(',', ':')))
        elif tag == 'ZOMBIE_HIT':
            dmg = int(val) if is_num(val) else 3
            out.append(f'damage @p {dmg} minecraft:mob_attack')
            out.append(f'tellraw @a [{{"text":"[CraftC] ","color":"green"}},{{"text":"> ZOMBIE_HIT {dmg} -> damage @p {dmg}","color":"red"}}]')
        elif tag == 'STAMINA':
            out.append('effect give @p minecraft:hunger 2 35 true')
        elif tag == 'EAT':
            out.append(at + 'playsound minecraft:entity.generic.eat player @s')
            out.append(at + 'particle minecraft:heart ^ ^1.5 ^0.5 0.4 0.3 0.4 0 5')
            out.append('effect give @p minecraft:saturation 1 2 true')
            out.append('effect give @p minecraft:instant_health 1 0 true')
            out.append('tellraw @a [{"text":"[CraftC] ","color":"green"},{"text":"> EAT -> saturation + heal","color":"aqua"}]')

    def build_setup_and_entry(self):
        # Arena + environment setup function
        arena = [
            '# CraftC 1.21.4 Combat Arena, Loadout & BossBar Setup',
            'difficulty easy',
            'gamemode survival @p',
            'gamerule doMobSpawning false',
            'time set night',
        ]
        arena += [f'kill @e[type=minecraft:{m}]' for m in HOSTILE]
        arena += [
            'execute at @p run fill ~-11 ~-1 ~-11 ~11 ~-1 ~11 minecraft:stone_bricks',
            'execute at @p run fill ~-10 ~ ~-10 ~10 ~5 ~10 minecraft:air',
            'execute at @p run fill ~-11 ~ ~-11 ~11 ~2 ~-11 minecraft:obsidian',
            'execute at @p run fill ~-11 ~ ~11 ~11 ~2 ~11 minecraft:obsidian',
            'execute at @p run fill ~-11 ~ ~-11 ~-11 ~2 ~11 minecraft:obsidian',
            'execute at @p run fill ~11 ~ ~-11 ~11 ~2 ~11 minecraft:obsidian',
            'execute at @p run setblock ~-10 ~1 ~-10 minecraft:torch',
            'execute at @p run setblock ~10 ~1 ~-10 minecraft:torch',
            'execute at @p run setblock ~-10 ~1 ~10 minecraft:torch',
            'execute at @p run setblock ~10 ~1 ~10 minecraft:torch',
            'execute at @p run setblock ~ ~1 ~-10 minecraft:torch',
            'execute at @p run setblock ~ ~1 ~10 minecraft:torch',
            'execute as @p at @p rotated ~ 0 run tp @s ~ ~1 ~ ~ 0',
            'item replace entity @p hotbar.0 with minecraft:iron_sword',
            'item replace entity @p hotbar.1 with minecraft:cooked_beef 16',
            'effect give @p minecraft:instant_health 1 10 true',
            'effect give @p minecraft:saturation 1 20 true',
            'bossbar remove craftc:steve_hp',
            'bossbar remove craftc:zombie_hp',
            'bossbar add craftc:steve_hp {"text":"CraftC | Steve HP: 20/20","color":"green"}',
            'bossbar set craftc:steve_hp max 20',
            'bossbar set craftc:steve_hp value 20',
            'bossbar set craftc:steve_hp color green',
            'bossbar set craftc:steve_hp players @a',
            'bossbar add craftc:zombie_hp {"text":"CraftC | Zombie Target","color":"red"}',
            'bossbar set craftc:zombie_hp max 20',
            'bossbar set craftc:zombie_hp value 20',
            'bossbar set craftc:zombie_hp color red',
            'bossbar set craftc:zombie_hp players @a',
            'execute as @p at @p rotated ~ 0 run summon minecraft:zombie ^ ^1 ^5.5 {NoAI:1b,PersistenceRequired:1b}',
        ]
        self.files['setup_arena'] = arena

        # Scoreboard constants & globals init
        init = [
            '# CraftC Scoreboard Registers & Constant Pool',
            'scoreboard objectives remove craftc_vars',
            'scoreboard objectives add craftc_vars dummy "CraftC Registers"',
        ]
        for c in sorted(self.constants):
            cname = f'#c_neg{abs(c)}' if c < 0 else f'#c_{c}'
            init.append(f'scoreboard players set {cname} craftc_vars {c}')
        for gname, ginfo in self.globals.items():
            if ginfo[0] == 'scalar':
                init.append(f'scoreboard players set G${gname} craftc_vars {ginfo[1]}')
            else:
                for k in range(ginfo[1]):
                    init.append(f'scoreboard players set G${gname}${k} craftc_vars 0')
        self.files['init'] = init

        # Top-level entry point: /function craftc:main
        total_cmds = sum(len([l for l in lines if l and not l.startswith('#')]) for lines in self.files.values()) + 8
        main_entry = [
            f'# CraftC Datapack Entry Point (/function craftc:main — {total_cmds} compiled commands)',
            'function craftc:setup_arena',
            'function craftc:init',
            f'tellraw @a [{{"text":"[CraftC] ","color":"green"}},{{"text":"Executing craftc:main ({total_cmds} compiled commands)","color":"white"}}]',
            'function craftc:fn_main',
            'execute if score main$p__hp craftc_vars matches 0..100 store result bossbar craftc:steve_hp value run scoreboard players get main$p__hp craftc_vars',
            'bossbar set craftc:zombie_hp value 0',
            'title @a times 10 70 20',
            'title @a title {"text":"EXECUTION COMPLETE!","color":"green","bold":true}',
            'title @a subtitle [{"text":"Exit Code: ","color":"gold"},{"score":{"name":"#ret","objective":"craftc_vars"},"color":"yellow"}]',
            'tellraw @a [{"text":"[CraftC] ","color":"green"},{"text":"> Program finished (exit ","color":"aqua"},{"score":{"name":"#ret","objective":"craftc_vars"},"color":"yellow"},{"text":")","color":"aqua"}]',
        ]
        self.files['main'] = main_entry

    def render_preview(self):
        """Combines all generated .mcfunction files into a single readable listing for build/out.mcfunction."""
        order = ['main', 'init', 'setup_arena'] + sorted(k for k in self.files if k not in ('main', 'init', 'setup_arena'))
        blocks = []
        total_cmds = sum(len([l for l in self.files[k] if l and not l.startswith('#')]) for k in order)
        blocks.append(f'# == CRAFTC MINECRAFT 1.21.4 DATAPACK ({len(order)} functions, {total_cmds} commands) ==')
        blocks.append('# Deploy location: world/datapacks/craftc_pack/data/craftc/function/*.mcfunction')
        blocks.append('# In-game trigger: /reload   then   /function craftc:main\n')
        for k in order:
            blocks.append(f'# ----------------------------------------------------------------------')
            blocks.append(f'# FILE: data/craftc/function/{k}.mcfunction')
            blocks.append(f'# ----------------------------------------------------------------------')
            blocks.extend(self.files[k])
            blocks.append('')
        return '\n'.join(blocks).rstrip()


def write_datapack(files, pack_dir):
    """Writes pack.mcmeta and all data/craftc/function/*.mcfunction files cleanly."""
    if os.path.isdir(pack_dir):
        shutil.rmtree(pack_dir)
    fn_dir = os.path.join(pack_dir, 'data', 'craftc', 'function')
    os.makedirs(fn_dir, exist_ok=True)
    mcmeta = {
        'pack': {
            'pack_format': 61,  # Native Minecraft 1.21.4 datapack format
            'supported_formats': {'min_inclusive': 48, 'max_inclusive': 99},
            'description': 'CraftC Compiled Program Datapack (CS-424)'
        }
    }
    with open(os.path.join(pack_dir, 'pack.mcmeta'), 'w', encoding='utf-8') as f:
        json.dump(mcmeta, f, indent=2)
    for name, lines in files.items():
        with open(os.path.join(fn_dir, f'{name}.mcfunction'), 'w', encoding='utf-8') as f:
            f.write('\n'.join(lines) + '\n')
    return pack_dir


def generate_mcfunction(code, types=None, pack_dir=None):
    """Compiles optimized TAC to .mcfunction files; writes datapack if pack_dir is given."""
    files, preview = MCCodeGen(code, types).compile()
    if pack_dir:
        write_datapack(files, pack_dir)
    return files, preview
