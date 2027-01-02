# Event and observation schema (v0)

The simulator is the sole authority for legality and state transitions. Policies receive an observation, submit one action, and never mutate state directly.

## Event log

One JSON object per line (JSONL), one complete hand per file or manifest entry. Every record has:

- `schema_version`: integer, initially 0.
- `hand_id`: stable unique hand identifier.
- `seq`: strictly increasing event index within a hand.
- `wall_seed`: deterministic seed for replay.
- `actor`: seat index 0–3, or null for system events.
- `type`: event discriminator.
- `payload`: event-specific fields.

Initial event vocabulary:

| Event | Required payload |
|---|---|
| `HandStarted` | dealer, round, initial scores, wall commitment |
| `TileDrawn` | seat, tile, draw_source (live/replacement) |
| `FlowerRevealed` | seat, flower |
| `TileDiscarded` | seat, tile |
| `ChiClaimed` | seat, source_seat, claimed_tile, consumed_tiles |
| `PonClaimed` | seat, source_seat, tile |
| `KanDeclared` | seat, kind (open/concealed/supplemental), tile |
| `WinDeclared` | seat, kind (self_draw/discard/rob_kan), winning_tile, payer |
| `HandDrawn` | reason |
| `HandSettled` | score_delta[4], flower_total, fan_multiplier, result |
| `HandEnded` | next_dealer, dealer_streak |

Do not put hidden hands in the public event stream. Private deal events belong in a separate privileged replay channel used only by offline training and deterministic replay.

## Observation contract

A policy observation is generated from a seat-relative view:

- own concealed hand and own flowers;
- all public melds, discards, exposed flowers, and public action history;
- seat/dealer/round, score and remaining-wall count;
- current phase, pending claim tile and claimant source;
- legal action mask and structured legal-action parameters.

Never include opponents' concealed tiles, future wall order, or private RNG state in policy observations. Training/evaluation code may access those only in the simulator/replay loader, not in the policy interface.

## Action contract

Actions are typed, not free-form strings:

- `Discard { tile }`
- `Chi { consumed_tiles[2] }`
- `Pon { tile }`
- `OpenKan { tile }`
- `ConcealedKan { tile }`
- `SupplementalKan { tile }`
- `Win`
- `Pass`

Every action must be checked against the engine-generated legal action set. Invalid actions are rejected and counted; they are never silently coerced.

## Replay invariants

- Sequence numbers are contiguous.
- Every tile is accounted for exactly once across wall, hands, melds, discards, and flowers.
- Each ordinary tile type occurs four times; each flower occurs once.
- A public replay can be reconstructed without revealing concealed opponent tiles.
- Applying the same event stream to the same rules version produces identical public state and settlement.
