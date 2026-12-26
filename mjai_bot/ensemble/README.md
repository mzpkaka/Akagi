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
