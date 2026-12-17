# CraftC — CS-424 Compiler Construction Term Project

CraftC compiles `.craft` programs (a small, statically typed, integer-only language with a Minecraft
theme) through all six compiler phases into **x86-64 NASM assembly** and a **native executable**.
An optional RCON bridge replays the program's actions inside a live Minecraft world.

```
demo.craft → [1 Lexer] → tokens.txt → [2 Parser] → ast.txt → [3 Semantic] → semantic.txt
           → [4 TAC] → out.tac → [5 Optimizer] → out_opt.tac → [6 Codegen] → out.asm
           → nasm + gcc → out.exe → (optional) mc_bridge.py → Minecraft
```

## Setup (Windows)

1. **Python 3.10+**, then: `pip install -r requirements.txt` (installs `ply` and `mcrcon`)
2. **NASM**, and add it to PATH (`nasm -v` should work)
3. **MinGW-w64 x86_64 gcc**, e.g. MSYS2 `mingw-w64-ucrt-x86_64-gcc` or WinLibs, on PATH (`gcc --version` should say x86_64)

## Usage

```bash
# GUI (editor + Compile / Run Console / Run in Minecraft + one tab per phase)
python ui/gui.py

# Command line: writes every phase's output into build/
python compiler/driver.py samples/zombie_fight.craft --run
python compiler/driver.py samples/error_tests.craft          # semantic error demo
python compiler/driver.py samples/lex_error.craft            # lexical error demo
python compiler/driver.py samples/syntax_error.craft         # syntax error demo
```

| Output file | Phase |
|---|---|
| `build/tokens.txt` | 1. Token table (line, token type, lexeme) |
| `build/ast.txt` | 2. Indented Abstract Syntax Tree |
| `build/semantic.txt` | 3. Symbol tables for every scope |
| `build/out.tac` | 4. Three-Address Code quadruples |
| `build/out_opt.tac` | 5. Optimized TAC + optimization report + before/after diff |
| `build/out.asm` | 6. NASM x86-64 assembly (each TAC line kept as a comment) |
| `build/out.exe` | Native executable (nasm -f win64 + gcc) |

`--target linux` produces an ELF64 build (System V ABI) for testing on Linux; the default target
is `win64` on Windows.

## The language

```
block Sword { int baseDmg; int bonus; };          // struct: integer fields
entity Steve {                                     // class: fields + methods
    int hp;
    craft heal(int amt) { hp = hp + amt; drop hp; }
};
int kills;                                         // global (constant initializers only)
craft add(int a, int b) { drop a + b; }            // function, 'drop' = return
craft main() {                                     // mandatory entry point
    Sword iron;  Steve p;  int waves[2];  int i = 0;
    iron.bonus = 1;  p.hp = 10;
    while (i < 2) { waves[i] = add(i, iron.bonus); i = i + 1; }
    if (p.heal(5) >= 15) { say(p.hp); } else { eat(); }
    move(1); hit(6); zombieHit(3); useStamina(); eat();
    drop 0;
}
```

- Types: `int` (64-bit), 1-D `int` arrays, `block` and `entity` instances. Operators: `+ - * /`,
  unary `-`, `< > <= >= == !=` (comparisons are non-associative: `a < b == c` is a syntax error).
- `if`/`else` and `while` bodies always need braces, which is why the grammar has no dangling-else conflict.
- Inside a method, fields are used by name (`hp`) and sibling methods can be called directly.
- Local scalars start at 0; arrays and instance fields are uninitialized (as in C).
- Reserved for the compiler: names containing `__`, `t<digits>`, and `self`.

### Grammar (LALR(1), 0 conflicts)

```
program    → top*
top        → var_decl | func_decl | block ID { field+ } ; | entity ID { (field | func_decl)+ } ;
field      → int ID ;
func_decl  → craft ID ( [int ID {, int ID}] ) { stmt* }
var_decl   → int ID ; | int ID = expr ; | int ID [ NUM ] ; | ID ID ;
stmt       → var_decl | lvalue = expr ; | call ; | drop expr ; | say ( expr ) ;
           | if ( expr ) { stmt* } [else { stmt* }] | while ( expr ) { stmt* }
           | move ( expr ) ; | hit ( expr ) ; | zombieHit ( expr ) ; | useStamina ( ) ; | eat ( ) ;
lvalue     → ID | ID [ expr ] | ID . ID
expr       → expr op expr | - expr | ( expr ) | NUM | lvalue | call
call       → ID ( args ) | ID . ID ( args )
precedence : unary -  >  * /  >  + -  >  comparisons (non-assoc)
```

## Design decisions

- **Flattening**: `iron.bonus` becomes the variable `iron__bonus`; `p.heal(5)` becomes
  `call Steve__heal` with the hidden first argument `&p__hp` (the instance's address, like C++ `this`).
  Inside a method, field *k* is read as `self[k]`, using the same array-load instruction as arrays.
- **Frame layout**: declarations get stack slots in declaration order at ascending addresses, so an
  instance's fields are contiguous and `self[k]` works. Temporaries are placed after them.
  `[rbp-8]` holds the saved `rbx`.
- **Calling convention (CraftC functions)**: arguments are pushed right-to-left (arg *i* at
  `[rbp+16+8i]`), the result comes back in `rax`, and the caller pops. A pad keeps `rsp` 16-byte aligned.
- **printf (Windows x64 ABI)**: `rcx` = format, `rdx` = value, 32 bytes of shadow space, 16-byte alignment.
- **Optimizer**: constant folding and propagation inside basic blocks (facts are forgotten at labels
  and, for globals and fields, at calls), then dead-code elimination of unread side-effect-free
  assignments and unreachable code, repeated until nothing changes. Writes to fields (`x__y`) and
  globals are never removed because a method or another function may read them.

## Minecraft visualizer (optional)

1. Get a Vanilla Java `server.jar` (**1.19.4 or newer**, needed for `/damage`) and set these in `server.properties`:
   `enable-rcon=true`, `rcon.port=25575`, `rcon.password=craftc123`, `white-list=false`
   (new servers turn the whitelist on), and `online-mode=false` only if you use an offline launcher
   Shortcut on Windows: run `mc_server/start_server.bat`, which downloads the server and Java on first run,
   accepts the Minecraft EULA and sets the RCON settings above for you.
2. Start the server, join `localhost` from the Minecraft client and face an open area.
3. Click **Run in Minecraft** in the GUI, or run `python minecraft/mc_bridge.py build/out.exe`.

The bridge runs `out.exe` to completion, captures its output, sets up the arena (night time with wild
monster spawning switched off and nearby hostile mobs cleared, easy difficulty, survival mode, full
health, one stationary zombie 5.5 blocks in front of you), and
replays every line 0.8 s apart: `MOVE` teleports the player forward, `HIT` shows a sweep particle and
damages the zombie, `ZOMBIE_HIT` damages the player, `STAMINA` drains hunger, `EAT` plays the eating
sound and refills, and plain numbers from `say` appear in chat. A new zombie is summoned whenever none is
nearby, which is how wave 2 gets its zombie.
`--dry-run` prints the commands without Minecraft; `--test` is the Milestone-1 RCON smoke test.

## Repository

```
compiler/  lexer.py parser.py semantic.py tac_gen.py optimizer.py codegen.py driver.py
ui/        gui.py
minecraft/ mc_bridge.py
mc_server/ start_server.bat setup_and_start.ps1 rcon_send.py   (local demo server helper)
samples/   zombie_fight.craft small_example.craft error_tests.craft lex_error.craft syntax_error.craft
report/    CraftC_Report.pdf
```
