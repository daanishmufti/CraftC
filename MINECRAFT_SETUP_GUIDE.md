# CraftC — Complete Minecraft 1.21.4 + TLauncher Setup & Live Showcase Guide

This guide walks you step by step through setting up and showcasing **CraftC** visually inside **Minecraft 1.21.4 using TLauncher** (as well as official launchers) on Windows.

---

## 1. What Is Already Configured for You

The local server script (`mc_server/setup_and_start.ps1`) is **pre-configured out of the box for TLauncher + Minecraft 1.21.4**:
- **Minecraft Version**: `1.21.4` (automatically downloads and SHA1-verifies Mojang's official `1.21.4` `server.jar` on first run).
- **TLauncher / Offline Mode**: `online-mode=false` and `enforce-secure-profile=false` are automatically written to `mc_server/server.properties`, so TLauncher joins `localhost` immediately with **zero** `"Invalid session"` errors.
- **RCON Live Compiler Bridge**: `enable-rcon=true`, `rcon.port=25575`, `rcon.password=craftc123`, `white-list=false`, and `spawn-protection=0` are pre-set.
- **Clean Superflat Arena World**: `level-type=minecraft\:flat` with wild mob spawning turned off so only CraftC's compiled combat arena and zombies appear.

---

## 2. Step-by-Step Setup (First-Time Run)

### Step 1 — Launch the CraftC IDE
Double-click **`Run_CraftC_IDE.bat`** in the root of the repository (or run from PowerShell):
```powershell
powershell -ExecutionPolicy Bypass -File .\setup_toolchain.ps1
python ui\gui.py
```
- This automatically verifies `ply`, `mcrcon`, `nasm`, and `gcc`, opens **CraftC IDE** with `samples/zombie_fight.craft`, and compiles all **6 compiler phases + both backends** (`build/out.exe` and `build/craftc_pack/`).

### Step 2 — Start the Local Minecraft 1.21.4 Server
Click **`Start MC Server`** directly in the CraftC IDE toolbar (or double-click **`mc_server\start_server.bat`**).

1. On the **first run** (~30–60 seconds depending on internet speed):
   - Detects your installed **Java 21+ / Java 25** automatically (or downloads portable Java 21 if needed).
   - Downloads official **Minecraft 1.21.4 `server-1.21.4.jar`** (~52 MB).
   - Creates `eula.txt` (`eula=true`) and `server.properties` (`online-mode=false`, `rcon.port=25575`).
   - Mounts your compiled datapack at `mc_server/world/datapacks/craftc_pack`.
2. Wait until the server console window displays:
   ```text
   [Server thread/INFO]: Done (...s)! For help, type "help"
   [RCON Listener #1/INFO]: RCON running on 0.0.0.0:25575
   ```
3. Look at the bottom-right footer of **CraftC IDE** — it will automatically turn **emerald green**:
   ```text
   ● Local MC Server RCON Connected (localhost:25575 • ~1.5ms)
   ```

> **Windows Firewall Prompt**: If Windows Defender Firewall pops up asking to allow Java (`OpenJDK Platform binary`) on Private networks, click **Allow**.

### Step 3 — Open TLauncher & Join `localhost`
1. Open **TLauncher**.
2. Enter any username you like (e.g. `Steve` or your name).
3. In the version dropdown, select **`Release 1.21.4`** (vanilla `1.21.4` or `OptiFine 1.21.4` / `Fabric 1.21.4` — all connect cleanly to vanilla `1.21.4` servers!) and click **Enter the game**.
4. Once Minecraft 1.21.4 opens:
   - Click **Multiplayer** (check *"Do not show this screen again"* &rarr; **Proceed** if prompted).
   - Click **Direct Connection** (or **Add Server**).
   - In **Server Address**, type:
     ```text
     localhost
     ```
   - Click **Join Server**.
5. You are now inside the local CraftC showcase world! Arrange **Minecraft 1.21.4** on one side of your screen and **CraftC IDE** on the other side.

---

## 3. Running & Showcasing Your Compiled Code Visually

You have **two live visual showcase modes** ready to demonstrate during your Viva / presentation:

### Mode A — Live Compiled `x86-64` Binary + Streaming RCON Bridge (Recommended Primary Demo)
1. In **CraftC IDE**, open `samples/zombie_fight.craft` (or edit any values, e.g. change `iron.baseDmg = 4;` to `10;` or add extra waves!).
2. Press **`F5` (`Compile`)** to show the instructor:
   - **Tab 1 (`Tokens`)**: 370+ scanned tokens with line numbers.
   - **Tab 2 (`AST`)**: Zero-conflict LALR(1) Abstract Syntax Tree.
   - **Tab 3 (`Semantic`)**: 3-pass scoped symbol tables (`Sword`, `Steve`, `main`).
   - **Tab 4 (`Raw TAC`)**: Machine-independent quadruples (`iron__baseDmg`, `Steve__takeHit(self, dmg)`).
   - **Tab 5 (`Optimized TAC`)**: 5-pass optimization report (`-31%+` reduction) with **green/red diff highlighting** (`unused = 7 * 6` eliminated, `2 * 3 / 3` folded to `2`, `bonus * 2` strength-reduced to `bonus << 1`).
   - **Tab 6 (`x86-64 ASM`)**: NASM assembly with peephole summary, `shl`/`sar` shifts, and real-time `call fflush`.
   - **Tab 7 (`.mcfunction`)**: Native Minecraft 1.21.4 Scoreboard Datapack code.
3. Click **`Run in Minecraft`** in the toolbar!
4. Watch **both** the `Live RCON` tab and your **Minecraft 1.21.4** window simultaneously:
   - A torch-lit **Stone-Brick & Obsidian Combat Arena** builds around your character.
   - Your hotbar receives an **Iron Sword** and **Cooked Beef**.
   - **Green & Red BossBars** appear at the top (`CraftC | Steve HP: 20/20 | Wave 1/2` and `Wave 1 Zombie HP: 20/20`).
   - Every compiled instruction streams live from `build/out.exe` over RCON:
     - `move(1)` teleports you forward toward the Zombie (`[CraftC] > MOVE 1 -> tp @s ^ ^ ^1.5`).
     - `hit(dmg)` triggers a white `sweep_attack` slash + damage heart particles and lowers the Red BossBar (`[CraftC] > HIT 6 -> damage zombie 6`).
     - `p.takeHit(3)` deals zombie counterattack damage and updates your Green BossBar (`[CraftC] > ZOMBIE_HIT 3 -> damage @p 3`).
     - `p.refuel()` plays the eating sound, spawns floating hearts, and heals you (`[CraftC] > EAT -> saturation + heal`).
     - Between Wave 1 and Wave 2, `iron.bonus = iron.bonus + 1` upgrades your sword with an **enchanted purple glow** (`Sharpness I`) and anvil chime!
     - After Wave 2 falls, XP orbs drop and an emerald & gold **`WAVE 2 CLEARED!`** banner appears across the screen (`Kills: 2 | Final HP: 18 | Exit Code: 0`).

### Mode B — Pure In-Server Native `.mcfunction` Datapack Execution
1. Click **`Deploy Datapack`** in the CraftC IDE toolbar (or run `python minecraft\mc_bridge.py --datapack`).
2. This copies `build/craftc_pack/` into `mc_server/world/datapacks/craftc_pack/`, sends `/reload` to Minecraft 1.21.4, and invokes `/function craftc:main` so the entire program runs directly inside Minecraft's own Scoreboard VM (`craftc_vars`)!
   - *(Optional manual trigger)*: In the server console window, type `op <YourTLauncherUsername>` once; then inside Minecraft chat you can type `/function craftc:main` or `/scoreboard objectives setdisplay sidebar craftc_vars` to show the live compiler registers right on the Minecraft sidebar!

---

## 4. Command-Line Quick Reference

```powershell
# Compile dual targets (x86-64 exe + Minecraft 1.21.4 datapack) and run on console:
python compiler\driver.py samples\zombie_fight.craft --run

# Stream compiled out.exe live into Minecraft 1.21.4 over RCON:
python minecraft\mc_bridge.py build\out.exe

# Preview all generated RCON commands without starting Minecraft:
python minecraft\mc_bridge.py build\out.exe --dry-run

# Deploy & run the compiled .mcfunction datapack natively on the server:
python minecraft\mc_bridge.py --datapack

# Run the automated compiler & datapack test suite:
python tests\test_compiler_pipeline.py

# Start server for a different Minecraft version or official online account if ever needed:
powershell -ExecutionPolicy Bypass -File .\mc_server\setup_and_start.ps1 -Version 1.21.4 -Offline $true
```

---

## 5. Troubleshooting FAQ

| Issue | Solution |
|---|---|
| **`Failed to log in: Invalid session`** | Make sure you started the server via `mc_server\start_server.bat` (which sets `online-mode=false` for TLauncher). If the server was already running with old settings, type `stop` in the server console and start it again. |
| **`Incompatible client! Please use 1.21.4`** | Select **`Release 1.21.4`** in TLauncher before clicking *Enter the game*. |
| **`Cannot reach Minecraft RCON at localhost:25575`** | Wait until the server console finishes loading the spawn area and prints `RCON running on 0.0.0.0:25575`. |
| **Want to stop the Minecraft server cleanly** | Click the server console window and type `stop` + press `Enter`. |
