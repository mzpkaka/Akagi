# Yixing Mahjong Training System

An independent research workspace for a native four-player Yixing Mahjong simulator and AI training pipeline. This directory is deliberately isolated from Akagi's riichi HUD/runtime.

## Current status

**Phase 1 — deterministic setup primitives.** The workspace now implements the 144-tile inventory, flower scoring primitives, seeded wall shuffle, explicit live/replacement ends, flower replacement, four-seat initial dealing, and unit tests. It is not yet a complete game engine and must not be used to train a policy until legal actions, round transitions, settlement, and rule tests are complete.

## Workspace

- `crates/yixing-core`: rule primitives, deterministic tile inventory, flower accounting.
- `crates/yixing-sim`: seeded wall shuffle, live/replacement draws, flower replacement, and four-seat initial deal.
- `docs/RULES_AUDIT.md`: rules extracted from the reference implementation and known defects.
- Future crates: `yixing-sim` (four-seat state machine and fast simulator), `yixing-data` (event/replay schema), `yixing-rl` (PyTorch training pipeline), `yixing-cli` (reproducible workflows).

## Build and test

Requires stable Rust:

```powershell
cargo test --workspace
```

## Rule source and licensing

The reference rules are inspected from [oracis/yixing-mahjong](https://github.com/oracis/yixing-mahjong). This workspace re-implements rule primitives rather than copying its JavaScript implementation. Mortal's architecture is a research reference; its source is AGPL-3.0-or-later, so no Mortal source is copied into this workspace. See [Equim-chan/Mortal](https://github.com/Equim-chan/Mortal).

## Training pipeline target

1. Deterministic, tested rules and legal-action generation.
2. Headless four-player simulator with seeded wall generation and complete event logs.
3. Heuristic-agent self-play to generate bootstrap data.
4. Supervised policy/value initialization and a rank/score outcome predictor.
5. Offline Q-learning, followed by anchored self-play and paired duplicate evaluation.
6. Versioned checkpoints, TensorBoard metrics, reproducible configs, and export.

No model is considered stronger based on raw win rate alone; promotion must use paired fixed-seed seat rotations and confidence intervals.


CI runs formatting and unit tests for this workspace on every change to `yixing-training/**`.
