# Three-model ensemble host

This Akagi bot slot is **analysis-only**. It never returns a model's selected action for execution and never automates discards, calls, or riichi decisions. It consumes the same batched MJAI event stream for all configured analysis backends and returns only HUD metadata (`type: none`).

Mortal, Epsilon-Prism v2, and Mikiri each contribute their own top-1 suggestion. Identical top-1 actions are grouped into one row with all contributing model names; different actions remain separate. There is no voting threshold, consensus status, or preferred executor.

## One-shot installation

Use Python 3.12 and run this once from the Ensemble bot folder:

```sh
python install_all.py
```

The installer:
- Installs `uv` automatically if it is missing.
- Downloads the official Mortal 3P/4P archives, verifies their SHA-256 digests, and prepares isolated Python environments.
- Downloads the official Mikiri v2613 x64 runtime and its 3P/4P weights.
- Places all files under this bot folder.

Supported installer platforms are Windows x64 and Linux x64. Mortal's published libriichi packages require Python 3.12. PyTorch downloads can be large. Keep the Mikiri `MODEL-LICENSE.txt` beside its model files.

After installation, the bot auto-discovers Mortal and Mikiri. You do not need to paste executable paths into the bot settings. Optional explicit command settings still override the discovered defaults.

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
```

## Epsilon-Prism v2

Epsilon is intended for local self-play analysis in this development branch. Configure `epsilon_command` with a local bridge that implements the ensemble's persistent MJAI JSONL subprocess protocol (one event-array line in, one JSON object line out).

The official Epsilon Reviewer desktop application is not itself such a bridge, and this repository does **not yet include a verified MJAI-to-Prism state adapter**. Do not treat setting the command to the Reviewer executable as a working integration. The actual Epsilon adapter and model installation remain outstanding; no Epsilon recommendation is fabricated when it is unavailable.

## Runtime and HUD behavior

- All three models are advisory only; no model action is sent to the game for execution.
- Exactly one top-1 candidate is read from each responding backend.
- Matching action type, tile(s), and target are grouped; the row label lists the contributing model names.
- Different actions remain separate, without a consensus/no-consensus marker.
- Unavailable backends are reported as unavailable; no recommendation is fabricated.

Run unit tests with:

```sh
python -m unittest discover -s . -p 'test_*.py' -v
```

The unit tests validate host logic with fixtures. They do not replace end-to-end testing with the official model binaries and weights.
