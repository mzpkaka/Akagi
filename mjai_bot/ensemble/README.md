# Three-model ensemble host

This is one Akagi bot slot. Mortal is the only live action source; Mikiri is
advisory. Epsilon-Prism v2 is reserved for a separately implemented offline
replay workflow and is not started from live online match events.

The HUD reads only each active backend's first candidate. Identical
recommendations are merged into one row and the row label lists every agreeing
model (for example, `Mortal + Mikiri`). Different recommendations remain
separate rows.

## One-shot installation

Use Python 3.12 and run this once from the Ensemble bot folder:

```sh
python install_all.py
```

The installer:
- Installs `uv` automatically if it is missing.
- Downloads the official Mortal 3P/4P archives, verifies their SHA-256
  digests, and prepares isolated Python environments.
- Downloads the official Mikiri v2613 x64 runtime and its 3P/4P weights.
- Places all files under this bot folder.

Supported installer platforms are Windows x64 and Linux x64. Mortal's
published libriichi packages require Python 3.12. PyTorch downloads can be
large. Keep the Mikiri `MODEL-LICENSE.txt` beside its model files.

After installation, the bot auto-discovers Mortal and Mikiri. You do not need
to paste executable paths into the bot settings. Optional explicit command
settings still override the discovered defaults.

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

If you replace a weight file with a compatible model using the same expected
filename, the next game will load that file. Keep 3P and 4P weights in their
matching slots.

## Epsilon-Prism v2

The upstream Prism v760 (4P) and u3-v413 (3P) release notes explicitly say not
to use the model to view AI decisions or automate play during online matches
against people, including online mahjong services, or tournaments. The notice
does not make an exception for private rooms. Therefore Epsilon is deliberately
not wired to the live online HUD, even behind an enable switch.

A separate offline replay-analysis adapter and its unified Java/policy runtime
installer have not yet been completed. This repository does not currently
claim Epsilon is installed or operational. When the offline workflow is added,
it can have its own enable/disable setting without forwarding live match data.

## Runtime and HUD behavior

- Mortal alone controls the actual reaction returned to Akagi.
- Mikiri is advisory only.
- Exactly one top-1 candidate is read from each active backend.
- Matching action type, tile(s), and target are merged; all agreeing model
  names are shown in the row label.
- Different actions remain separate.
- Unavailable backends are reported as unavailable; no recommendation is
  fabricated.

Run unit tests with:

```sh
python -m unittest discover -s . -p 'test_*.py' -v
```

The unit tests validate host logic with fixtures. They do not replace
end-to-end testing with the official model binaries and weights.
