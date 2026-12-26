# Three-model ensemble host

This is one Akagi bot slot. Mortal is the only live action source; Mikiri is
advisory. The HUD reads only each backend's first candidate. Identical
recommendations are merged into one row and the row label lists every agreeing
model (for example, `Mortal + Mikiri`). Different recommendations remain
separate rows.

## Important Epsilon-Prism v2 restriction

The upstream Prism v760 (4P) and u3-v413 (3P) release notes explicitly say not
to use the model to view AI decisions or automate play during online matches
against people, including online mahjong services, or tournaments. The notice
does not make an exception for private rooms. For that reason this bot
deliberately does not start an Epsilon live backend: its HUD row says
"Offline replay only". Epsilon can be integrated as a separate offline
牌谱-review workflow, but it must not receive live online match events.

## Runtime contract

Each live backend command must start a persistent process speaking Akagi's
MJAI JSONL protocol: one input line containing an array of events, one output
line containing a reaction object. The process starts from this bot folder.
Leave a command blank to show that backend as unavailable.

## Current installers

### Mikiri

Run:

```sh
python install_mikiri.py
```

The installer downloads the official Mikiri v2613 x64 runtime and matching
3P/4P weights for Windows x64 or Linux x64. It prints the paths needed by the
adapter. Keep `MODEL-LICENSE.txt` with the model files.

### Mortal

Run:

```sh
python install_mortal.py
```

The installer downloads the official Mortal 3P/4P release archives, verifies
their SHA-256 digests, and prepares separate Python environments. It currently
requires Python 3.12 and `uv`. It prints the exact commands for the two Mortal
settings in Akagi.

### Epsilon-Prism v2

The live MJAI command setting is intentionally disabled by the ensemble host.
The upstream Epsilon project is a Java application with its own policy/runtime
and is not a generic MJAI stdin/stdout service. An offline replay adapter and
a unified Epsilon runtime installer have not yet been completed. Do not put an
Epsilon command in the live configuration.

## HUD behavior

- Exactly one top-1 candidate is read from each configured backend.
- Matching action type, tile(s), and target are merged; all agreeing model
  names are shown in the row label.
- Different actions remain separate.
- Mortal alone controls the actual reaction sent to Akagi.
- An unavailable backend is shown as unavailable; no recommendation is
  fabricated.

Run the unit tests with:

```sh
python -m unittest discover -s . -p 'test_*.py' -v
```

These tests validate the host logic with test fixtures. They do not replace
end-to-end testing with the official model binaries and weights.
