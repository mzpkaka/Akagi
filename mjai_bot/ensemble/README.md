# Four-model ensemble host

This Akagi bot slot is **analysis-only**. It never returns a model's selected action for execution and never automates discards, calls, or riichi decisions. It consumes Akagi's batched MJAI event stream and returns only HUD metadata (`type: none`).

Mortal, Epsilon-Prism v2, Miai, and PxR each contribute their own top-1 suggestion. PxR is available only in four-player games. Identical top-1 actions are grouped into one row with all contributing model names; different actions remain separate. There is no voting threshold, consensus status, or preferred executor.

## One-shot installation

Use Python 3.12 and run this once from this folder:

```sh
python install_all.py
```

The installer:
- Installs `uv` in an isolated installer environment if needed.
- Downloads Mortal 3P/4P and prepares its isolated Python environments.
- Downloads the Mikiri v2613 x64 runtime and 3P/4P weights.
- Downloads the official Epsilon-Prism 4P/3P release jars and snapshots, verifies their SHA-256 checksums, and compiles the two small Akagi MJAI bridge classes against the matching release APIs.\n- Installs PxR into the existing `pxr-mahjong` Conda environment when found, or creates a separate Python 3.12+ environment under `models/pxr/runtime/.venv`. PxR's PyTorch dependencies are kept separate from the Akagi host and Prism runtime.

**Epsilon install requirements:** Java 21 JDK (including `javac` and `jar`), Python 3.12, and internet access. No Maven installation or private package-registry credentials are required. The official jars include the Java inference engine; DJL may download the native CPU PyTorch runtime on first use (roughly 239 MB compressed and substantially more disk space after extraction). The bridge loads its model asynchronously so it does not block Akagi's per-reaction timeout; the first few HUD updates may therefore show Epsilon as unavailable while the model and native runtime are loading.

Mortal and Mikiri support Windows x64 and Linux x64. PxR requires Python 3.12+ and Rust 1.88+ when a source build is needed; on Windows pip may compile the Rust extension locally. The Epsilon release jars currently have a verified Windows x64 PyTorch JNI runtime only, so the Epsilon installer is restricted to Windows x64. Mortal's published libriichi wheels require Python 3.12. Keep the Mikiri `MODEL-LICENSE.txt` beside its model files.

You can install Epsilon separately with `python install_epsilon.py` if Mortal and Mikiri are already installed. Epsilon model paths are auto-discovered after installation; optional settings can override them. In Akagi's bot settings, explicitly enable **Enable Epsilon for local self-play analysis** to start the bridge. It defaults to off and should remain off for online games.

## Model folders

```text
ensemble/
  backends/
    mortal-3p/
    mortal-4p/
  models/
    mikiri/
      runtime/
      models/
        riichi-3p-2613.safetensors
        riichi-4p-2613.safetensors
      MODEL-LICENSE.txt
    epsilon/
      runtime/
        epsilon-akagi-bridge-3p.jar
        epsilon-akagi-bridge-4p.jar
        epsilon-prism-3p-all.jar
        epsilon-prism-4p-all.jar
      models/
        3p/
          policy.json
          m0/
        4p/
          policy.json
          m0/
```

## Epsilon-Prism v2 local bridge

The bridge uses version-matched official APIs. The 3-player adapter uses Epsilon's public `LiveTable` API and `Policy`; the 4-player v760 adapter uses `MjaiRoundState`, `PublicObservation`, `ActionGenerator`, and `ReviewPolicy`. Both consume Akagi's incremental MJAI event batches and expose only the observing seat's concealed hand to the policy. Each adapter evaluates the current legal decision and returns its own Top-1 HUD suggestion.

The bridge runs only when `epsilon_local_selfplay` is enabled. It reads the optional `epsilon_model_3p`, `epsilon_model_4p`, and `epsilon_device` settings from Akagi. Leave model paths blank to use the installed snapshots under `models/epsilon/models`. The installer configures the CPU PyTorch 2.11.0 runtime. GPU inference is not packaged by this installer and needs a separately matched DJL/CUDA native runtime. Windows also needs the Microsoft Visual C++ x64 Redistributable for the PyTorch native DLL.

The 4-player v760 and 3-player u3-v413 releases use different Epsilon API generations, so they are built as separate bridge processes rather than mixing incompatible jars. Epsilon code is GPL-3.0 and the published weights are MIT; review both license notices before redistributing the runtime or weights.

## PxR runtime and licensing

PxR uses the official `pxr_mahjong` package and RiichiEnv's event-driven `observe_event()` API. The bridge replays Akagi's MJAI events for the observing seat, calls `PxrPlayer.act_mjai()` only when that seat has a legal decision, and converts the top-1 result into HUD metadata. The selected action is never returned as an executable MJAI response. The default Python interpreter is auto-discovered at `%USERPROFILE%\\.conda\\envs\\pxr-mahjong\\python.exe`; set `pxr_python` in bot settings if the environment is elsewhere. `pxr_device` accepts `auto`, `cpu`, or `cuda`.

The PxR source code is MIT. The published model weights by **Shintaro Minami** are licensed **CC BY-NC 4.0** ([source repository](https://github.com/ShintaroMinami/pxr-mahjong)). The installer does not download or bundle weights. On first inference, the official package downloads them to the user's local cache (`~/.cache/pxr-mahjong/models`). The weights are non-commercial: do not use them commercially or redistribute them outside the license terms.

## Runtime and HUD behavior

- All four models are advisory only; no model action is sent to the game for execution.
- Exactly one top-1 candidate is read from each responding backend.
- Matching action type, tile(s), and target are grouped; the row label lists the contributing model names.
- Different actions remain separate, without a consensus/no-consensus marker.
- PxR is skipped in 3-player games. A backend that is not installed, is still loading, or has no decision for the current event contributes no fabricated recommendation.

Run host unit tests with:

```sh
python -m unittest discover -s . -p 'test_*.py' -v
```

After installing the official Mortal 3P/4P model assets, run its real CPU inference smoke test:

```sh
python smoke_test_mortal.py
```

You can test one mode with `python smoke_test_mortal.py 3p` or `python smoke_test_mortal.py 4p`. This starts the installed Mortal subprocess, feeds a small legal MJAI round fixture, and verifies that the model returns a non-empty recommendation. It does not execute the returned action in a game. The optional test may take several minutes while PyTorch and the model initialize.

The host unit tests use fixtures; the real Mortal inference smoke test requires the downloaded official runtimes and weights.
