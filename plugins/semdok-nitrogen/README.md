# Semdok NitroGen

Windows plugin for Semdok Harness 1.2.8 and later. It adds the browser_game_play tool, which plays keyboard-controlled browser games for you. Each run opens an isolated browser window, plays one visible game canvas, and closes the window when finished. Every run asks for your approval first.

Three ways to play:
- **practice**: a small built-in catching game, for trying it out. Nothing to install.
- **track**: follows two colors you name (your player and the thing to catch or hit) and moves left or right. Works for simple paddle and catcher games.
- **nitrogen**: NVIDIA's NitroGen model watches the game and presses the keys. It needs NitroGen running on a computer with an NVIDIA GPU (see Optional GPU setup).

## Install

In Semdok Harness, open the plugin market, find **Semdok NitroGen** and install it. Restart Semdok and open a new chat.

The first game run sets up the plugin's own Python packages (Playwright and Pillow, about 60 MB) under `~/.semdok/plugin-data/semdok-nitrogen`. That takes a minute once. It uses Microsoft Edge, which Windows already has, so no browser is downloaded.

The settings in cordis.patch.yml select Edge, a 90-second start window and a maximum of 180 seconds of play. The default play time is 30 seconds. To use a Python you already have, set `python` there to a Python 3.11 or later with Playwright and Pillow installed.

## Try it

For a paddle game where the ball and paddle share a color, supply the same hex value twice. For example, ask “Use browser_game_play in track mode at https://breakout.enclavegames.com/lesson10.html for 20 seconds with player and target both #0095DD.” Click the canvas and press F8. This preset looks for a wide paddle at the bottom and a small ball below the brick rows.

Ask Semdok “Use browser_game_play in practice mode for 15 seconds.” Approve the run. Orbit catch uses local color tracking. Its score counts catches. No model download is needed for practice.

For a horizontal catching game you own or have permission to automate, ask “Use browser_game_play in track mode at MY_GAME_URL for 30 seconds. My player is #4debd5 and the collectible is #ffbe55.” Substitute the real HTTPS URL and two distinct solid colors. This controller moves toward the average horizontal position of matching pixels. It needs one contrasting target and one player. It cannot interpret other objectives.

For a configured model, ask “Use browser_game_play in nitrogen mode at MY_GAME_URL with wasd for 45 seconds.” After approval, start the game yourself, click inside its canvas and press F8. Keep the game visible and focused. Escape stops play. You can also cancel the tool in Semdok. A pending prediction may take up to ten seconds to return. Do not enter credentials or expose personal information in the game window. Use only where automation is allowed.

The left stick and D-pad control arrow keys or WASD. South maps to Space and East to X. Other buttons, menu actions, pointer aiming, audio and gamepad-only inputs are unsupported. Games must use an HTML canvas on an HTTPS page or HTTPS frame. Some browser games reject automated input. A run report counts observations and key presses, without inferring a win.

## Optional GPU setup

The Windows client can use a separate computer with CUDA. This plugin contains adapter code only. Review the [NitroGen repository](https://github.com/MineDojo/NitroGen) and [NVIDIA model terms](https://huggingface.co/nvidia/NitroGen) before use. Use a trusted checkpoint. The released model reacts to recent images and can perform poorly on unfamiliar games.

On the GPU machine, create a dedicated Python 3.12 environment with compatible CUDA PyTorch. Copy bridge.py there, then run the following from its directory.

```sh
git clone https://github.com/MineDojo/NitroGen.git
python -m pip install -e ./NitroGen
python -m pip install pillow huggingface_hub
hf download nvidia/NitroGen ng.pt --local-dir weights
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Set SEMDOK_NITROGEN_TOKEN on the GPU host and in the Windows user environment to the same generated string. Keep it private. Fully restart Semdok after setting it. Run `python bridge.py weights/ng.pt` on the GPU host and wait for readiness. This adapter uses InferenceSession directly and serves one game at a time on 127.0.0.1 port 5587. Do not run the upstream serve.py for this plugin.

For a remote GPU, open an SSH tunnel on Windows with `ssh -N -L 127.0.0.1:5587:127.0.0.1:5587 USER@GPU_HOST`. Keep it open while playing. The bridge receives JPEG images of the selected canvas, including anything overlaid on it. Images remain in memory. Do not expose the bridge on a public port. Stop the bridge and tunnel with Ctrl+C when done.

## Checks and removal

Run `python -B tests.py` with port 5587 available for offline browser tests. The test server returns deterministic actions. It does not load model weights. To remove the plugin, uninstall it from the plugin market, or close Semdok, run `dsh plugin --profile desktop remove semdok-nitrogen`, and restart Semdok. Delete `~/.semdok/plugin-data/semdok-nitrogen` to remove its Python packages too.

## Summer 1

The experimental polytrack mode drives the standalone Kodub Summer 1 course using screenshots, the visible speed and checkpoint display, and timed arrow keys. It uses R to retry from the last checkpoint. Results depend on browser timing. The verified Semdok run used a separate Edge companion and a 720-second test limit. The regular desktop launch path for this mode remains unverified. Run evidence goes in Semdok-Races under the host home folder.
