# CraftC — CS-424 Compiler Construction Project

CraftC compiles `.craft` programs (a statically typed, imperative and object-oriented language with a Minecraft theme) through all **six classical compiler phases** into **dual executable targets**:
1. **Native x86-64 NASM Assembly** (`win64` PE and `linux` ELF64 executables) with a post-codegen peephole optimizer and unbuffered real-time stdout streaming.
2. **Native Minecraft 1.21.4 Datapack Commands** (`craftc_pack/data/craftc/function/*.mcfunction`) using Scoreboard registers (`craftc_vars`) and basic-block tail dispatch.

A built-in **Live Streaming RCON Visual Bridge** and the **8-tab CraftC Visual IDE** execute compiled programs live inside a local Minecraft 1.21.4 server (pre-configured for **TLauncher / offline mode** out of the box) with a torch-lit obsidian/stone-brick arena, synchronized BossBars, combat particles, enchanted weapon upgrades, and `[CraftC]` in-game command telemetry.

```text
demo.craft -> [1 Lexer] -> tokens.txt -> [2 Parser (LALR(1), 0 conflicts)] -> ast.txt
           -> [3 Semantic (3-Pass)] -> semantic.txt -> [4 TAC Quadruples] -> out.tac
           -> [5 5-Pass Optimizer] -> out_opt.tac
                 ├──> [6A x86-64 NASM + Peephole] -> out.asm -> out.exe -> Live RCON Bridge -> Minecraft 1.21.4
                 └──> [6B .mcfunction Codegen]    -> out.mcfunction -> craftc_pack Datapack -> Minecraft 1.21.4
```

## Quick Start (Windows + TLauncher Minecraft 1.21.4)

1. **Launch the IDE** (auto-installs `ply`, `mcrcon`, and portable `nasm` if needed):
   ```powershell
   .\Run_CraftC_IDE.bat
   ```
2. **Start the Local Minecraft 1.21.4 Server**:
   - Click **`Start MC Server`** inside the CraftC IDE toolbar (or run `mc_server\start_server.bat`).
   - Wait for `RCON running on 0.0.0.0:25575` (the IDE footer turns green: `● Local MC Server RCON Connected`).
3. **Join from TLauncher**:
   - Launch **Minecraft 1.21.4** in TLauncher &rarr; **Multiplayer** &rarr; **Direct Connection** &rarr; **`localhost`**.
4. **Run Visually**:
   - Click **`Run in Minecraft`** (streams native `out.exe` live over RCON) or **`Deploy Datapack`** (executes native `/function craftc:main`).

See **[MINECRAFT_SETUP_GUIDE.md](MINECRAFT_SETUP_GUIDE.md)** for the full step-by-step setup and Viva demonstration guide.

## Compiler Outputs (`build/`)

| Output Artifact | Compiler Phase |
|---|---|
| `build/tokens.txt` | **Phase 1 — Lexical Analysis**: Token table (line, token type, lexeme) |
| `build/ast.txt` | **Phase 2 — Syntax Analysis**: Indented LALR(1) Abstract Syntax Tree (`0` conflicts) |
| `build/semantic.txt` | **Phase 3 — Semantic Analysis**: 3-pass scoped symbol tables (`Global -> Entity/Block -> Local`) |
| `build/out.tac` | **Phase 4 — Intermediate Code**: Three-Address Code quadruples `(op, arg1, arg2, result)` |
| `build/out_opt.tac` | **Phase 5 — Multi-Pass Optimizer**: 5-pass optimized TAC + metrics + unified diff |
| `build/out.asm` & `build/out.exe` | **Phase 6A — x86-64 Backend**: Commented NASM assembly + peephole pass + native binary |
| `build/out.mcfunction` & `build/craftc_pack/` | **Phase 6B — Minecraft Backend**: Hot-reloadable Minecraft 1.21.4 Datapack (`pack_format: 61`) |

## Multi-Pass IR & Assembly Optimizations

1. **Pass 1 — Constant Folding & Algebraic Identities**: Compile-time evaluation of arithmetic/comparisons/branches plus `x+0`, `x*1`, `x*0`, `x-x`, and reflexive comparisons.
2. **Pass 2 — Constant & Copy Propagation**: Tracks scalar constants and variable copy chains inside basic blocks, invalidating globals and flattened `__` fields across `call` boundaries.
3. **Pass 3 — Strength Reduction**: Rewrites power-of-2 integer multiplications and divisions into bit shifts (`<<` / `>>`), emitting single-cycle `shl` and sign-bias-adjusted `sar` instructions instead of `imul`/`idiv`.
4. **Pass 4 — Local Common Subexpression Elimination (CSE)**: Canonicalizes commutative operations and reuses computed basic-block expressions.
5. **Pass 5 — Dead & Unreachable Code Elimination + Peephole Assembly Pass**: Strips unread pure stores, unused local declarations, post-`goto`/`ret` instructions, redundant stack reloads, and `cmp rax, 0` instructions.

## CLI & Automated Tests

```powershell
# Compile dual targets and execute native binary:
python compiler\driver.py samples\zombie_fight.craft --run

# Error diagnostics demos:
python compiler\driver.py samples\lex_error.craft
python compiler\driver.py samples\syntax_error.craft
python compiler\driver.py samples\error_tests.craft

# Run full unit & integration test suite:
python tests\test_compiler_pipeline.py
```
