# Three-model ensemble host

This is a single Akagi bot slot for three independent inference backends:

- Mortal is the authoritative action source.
- Epsilon-Prism v2 is advisory only.
- Mikiri is advisory only.

All three receive the same MJAI event batches concurrently. The HUD renders
exactly one row per model (its first/top candidate), never Top 5. Mortal's
action is the only action returned to Akagi.

## Runtime contract

Each configured command must start a persistent process speaking Akagi's MJAI
JSONL protocol: one input line containing an array of events, one output line
containing a reaction object. The process starts from this bot folder. Use an
adapter if a model's native interface differs. Leave a command blank to show
that backend as unavailable.

This commit implements the process host and the one-candidate-per-model HUD.
It does not bundle model weights or claim that the upstream engines already
speak this exact protocol. Their native launchers and weight formats still
need individual bridges and end-to-end validation.

## Setup

Install and activate this bot in Akagi's Bots tab, install its environment,
then configure the three MJAI adapter commands.

## Mikiri: implemented adapter

The bundled `mikiri_adapter.py` converts Akagi's event-array batches into the
one-event-per-line stream expected by `mikiri-cli`. It restarts the CLI on
`start_game` so the correct seat and player-count model are selected, and
returns the last non-`none` reaction in the batch.

To install the official x64 runtime and both model packages, run:

```sh
python install_mikiri.py
```

The installer currently supports Windows x64 and Linux x64, downloads the
official Mikiri v2613 runtime plus the matching 3p/4p packages, and prints the
paths to paste into the Ensemble settings. Keep the downloaded
`MODEL-LICENSE.txt` alongside the models. macOS and non-x64 platforms need a
separately built runtime.

## Other backends

Mortal's upstream Akagi v3 adapter is a separate bot package and can be used
as the configured `mortal_command` once installed beside this folder (for
example, `python ../mortal/bot.py`, with its own compatible Python
environment and model assets).

Epsilon-Prism v2 is not yet bridged. Upstream provides Java 21/DJL policy
runtimes and Prism releases, but its documented `play-riichi` and
`play-tenhou` commands are network clients, not a generic MJAI stdin/stdout
inference service. The Epsilon adapter must call the Prism policy against
Akagi's live legal-action state; simply feeding event lines to the Epsilon
CLI would be incorrect. Until that bridge is implemented and tested, leave
`epsilon_command` blank. The ensemble reports it as unavailable rather than
fabricating a suggestion.

## Mortal backend installer

The official Akagi Mortal release has separate 4-player and 3-player
archives. Install both into separate folders so each keeps its matching
`libriichi` binary and weights:

```sh
python install_mortal.py
```

This requires Python 3.12 and `uv`. It verifies the official release archive
SHA-256 digests and runs `uv sync` in each backend folder. Copy the printed
commands into the Ensemble settings for Mortal 4-player and Mortal 3-player.
The mode-specific command is selected from the player count in
`start_game.names` or `start_kyoku.scores/tehais`. Mortal is still the only
backend whose reaction controls the actual move.

## HUD and test contract

The ensemble deliberately reads only `meta.show.items[0]` from each backend
and emits one row per model. The tests in this folder cover top-1 selection,
mode detection, and Mikiri analysis-response conversion. Run them with:

```sh
python -m unittest discover -s . -p 'test_*.py'
```

## Epsilon-Prism v2 usage restriction

The upstream Prism v760 (4P) and u3-v413 (3P) release notes explicitly ask
users not to use the weights for real-time assistance or automated play in
online games or tournaments that prohibit AI help. Do not configure an
Epsilon live backend for those contexts. An offline replay-analysis adapter
is a separate task; the current Ensemble leaves Epsilon unavailable until
that safe workflow is selected and implemented.
