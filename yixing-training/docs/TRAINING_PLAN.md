# Training system plan

## Design principles

- Build a correct, deterministic native rules engine before training.
- Use the existing browser heuristic AI only as a bootstrap opponent/data generator, not as ground truth.
- Keep simulator, replay format, model observation, and UI separate.
- Train for long-run placement and score, not a proxy such as immediate flower count.
- Never let the policy observe opponents' concealed hands or future wall tiles.
- Keep experiments reproducible: immutable config, fixed seeds, versioned rules, checkpoints, and evaluation manifests.

## Planned stages

### Stage A — rules and simulator

Deliverables:
- full tile inventory and deterministic seeded shuffle;
- exact hand decomposition (standard hand, seven pairs, all-honors pattern);
- legal-action generation for draw/discard/claim phases;
- flower replacement, pass restrictions, kan interruption, wall exhaustion;
- settlement and dealer rotation;
- event-sourced replay and invariant checks.

Exit criteria: property tests, curated edge-case tests, and millions of random legal transitions without tile-accounting or state-machine violations.

### Stage B — bootstrap data

Run the existing heuristic policy and several controlled variants in the native simulator. Store full privileged replays plus seat-specific public observations. Split data by wall seed and generation batch to avoid train/validation leakage.

Do not call heuristic decisions optimal labels. Use them as demonstrations and initial behavior only.

### Stage C — supervised initialization

Train a legal-action-masked policy on bootstrap decisions. Track per-action loss and accuracy, calibration, illegal-action rate, and performance by game phase. Add a value/GRP head predicting final placement and score differential.

### Stage D — offline value learning

Use complete hand outcomes and a GRP-derived rank/score objective. Start with Monte-Carlo returns because the reward is delayed and the simulator can provide complete trajectories. Compare against conservative/offline baselines before adding more complex bootstrapping.

The rank-PT schedule must be a versioned config, not hard-coded. Log both expected rank points and raw score differential so a change in the reward schedule cannot hide regressions.

### Stage E — anchored self-play

Generate online games against a mixture of:
- current policy snapshots;
- previous promoted checkpoints;
- heuristic baselines;
- deliberately diverse policies.

Keep an anchor opponent pool to reduce policy collapse. Use bounded exploration and checkpoint rollback. Do not promote on training reward alone.

### Stage F — evaluation and export

Use duplicate wall seeds with challenger seat rotation across all four seats. Report:
- average placement and rank-PT;
- score differential;
- win/deal-in rates;
- confidence intervals and paired tests;
- results against each opponent tier.

Export a versioned inference checkpoint plus model metadata and observation/action schema version.

## Suggested network

Start with a residual convolutional encoder over tile channels and public-state channels, then a shared trunk with:
- legal-action policy head;
- value / expected placement head;
- optional auxiliary heads for shanten, wait count, and outcome prediction.

The action head must be parameterized by the structured action set and legal mask. Avoid a riichi-specific fixed 37-action layout; Yixing meld claims and flowers require their own action representation.

## Initial reward shape

Primary target: expected rank-PT change or final rank-PT, with score differential as a secondary diagnostic/auxiliary target. Do not reward every flower or every immediate shanten reduction directly: these are features of the game, not the objective.

Use a configurable rank-PT vector for four seats and test reward invariance under seat rotation. Store the exact vector in each experiment manifest.
