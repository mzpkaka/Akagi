# Three-model ensemble host

This Akagi bot slot is **analysis-only**. It never returns a model's selected action for execution and never automates discards, calls, or riichi decisions. It consumes Akagi's batched MJAI event stream and returns only HUD metadata (`type: none`).

Mortal, Epsilon-Prism v2, and Mikiri each contribute their own top-1 suggestion. Identical top-1 actions are grouped into one row with all contributing model names; different actions remain separate. There is no voting threshold, consensus status, or preferred executor.

## One-shot installation

Use Python 3.12 and run this once from this folder:

```sh
python install_all.py
```

The installer:
- Installs `uv` in an isolated installer environment if needed.
- Downloads Mortal 3P/4P and prepares its isolated Python environments.
- Downloads the Mikiri v2613 x64 runtime and 3P/4P weights.
- Downloads a pinned Epsilon source snapshot, builds the local MJAI bridge against the official Epsilon Reviewer backend, and downloads the official Epsilon-Prism 3P/4P snapshots.

**Epsilon build requirements:** Java 21 JDK (including `javac` and `jar`), Python 3.12, and internet access for the first Maven build. The first Epsilon build is large and can take several minutes; it includes the PyTorch CPU runtime. The bridge loads its model asynchronously so it does not block Akagi's per-reaction timeout. The first few HUD updates may therefore show Epsilon as unavailable while the model is loading.

Supported installer platforms are Windows x64 and Linux x64. Mortal's published libriichi wheels require Python 3.12. Keep the Mikiri `MODEL-LICENSE.txt` beside its model files.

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
        epsilon-akagi-bridge.jar
        epsilon-reviewer.jar
      models/
        3p/
          policy.json
          m0/
        4p/
          policy.json
          m0/
```

## Epsilon-Prism v2 local bridge

The bridge uses Epsilon's public `LiveTable` API, which is designed to replay MJAI events while retaining only the observing seat's concealed hand. It converts each event batch into an Epsilon observation and evaluates the current legal decision with the official PRISM policy. It supports 3-player and 4-player rules.

The bridge runs only when `epsilon_local_selfplay` is enabled. It reads the optional `epsilon_model_3p`, `epsilon_model_4p`, and `epsilon_device` settings from Akagi. Leave model paths blank to use the installed snapshots under `models/epsilon/models`. CPU is the default device; use `gpu0` only when the local DJL/PyTorch GPU runtime is correctly installed.

The source tree is downloaded from the pinned Epsilon commit at install time; it is not copied into Akagi. Epsilon is GPL-3.0. Review its license and model release terms before redistributing the built runtime or weights.

## Runtime and HUD behavior

- All three models are advisory only; no model action is sent to the game for execution.
- Exactly one top-1 candidate is read from each responding backend.
- Matching action type, tile(s), and target are grouped; the row label lists the contributing model names.
- Different actions remain separate, without a consensus/no-consensus marker.
- A backend that is not installed, is still loading, or has no decision for the current event contributes no fabricated recommendation.

Run host unit tests with:

```sh
python -m unittest discover -s . -p 'test_*.py' -v
```

These tests validate host logic with fixtures. End-to-end validation with official model binaries and weights is still required on the local machine.
