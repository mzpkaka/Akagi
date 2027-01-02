# Yixing rules audit

Reference: `oracis/yixing-mahjong/index.html` (TileUtils, CONFIG, YixingRules, MahjongGame, Controller).

## Rules confirmed in the reference implementation

- Tile inventory: 34 ordinary tile types, four copies each (136), plus eight unique flower tiles (144 total).
- Suited tiles: three suits numbered 1–9. Honors: four winds and three dragons.
- Flower cards are replaced from the wall and each contributes one flower.
- Pattern base flowers: menqing 4, qidui 10, pengpeng 6, qingyise 8, hunyise 6, shisanfeng/all-honors 13.
- When multiple flower patterns apply, add their values and subtract one for each additional pattern.
- Meld flowers:
  - Dragon pon/open kan/concealed kan: 2/4/5.
  - Seat-wind pon/open kan/concealed kan: 2/4/5.
  - Other-wind pon/open kan/concealed kan: 1/3/4.
  - Suited pon/open kan/concealed kan: 0/1/2.
  - Chi contributes no meld flowers.
- Concealed honor triplets: dragon or seat wind 3; other wind 2.
- Win thresholds: self-draw and robbing a kan use 2 flowers, or a solo wait; discard win uses 3 flowers, or 1 flower with a solo wait.
- Base point is 5. The reference doubles the score for each fan event.
- Self-draw: each of the three opponents pays the base win score.
- Discard win: discarder pays the base win score.
- Robbing a supplemental kan: kan declarer pays six times the base win score (one-payer rule).
- The reference treats a concealed kan as not breaking menqing; chi, pon and open kan do break it.

## Defects / ambiguities requiring correction or explicit tests

1. **Rob-kan winning tile omission:** `calcFlowers` appends the external winning tile only for `winType === 'rong'`, while the controller calls it with `qianggang`. Rob-kan hand analysis can therefore be performed without the winning tile. The new engine must normalize all external winning tiles before hand analysis.
2. **Seven-pairs boundary tests:** exact completion requires seven distinct tile types with count exactly two and no melds. The reference's shanten helper counts each distinct tile with count >= 2 once; a four-of-a-kind therefore contributes one pair, not two. That behavior is consistent with the exact completion rule, but needs explicit tests for four-of-a-kind and 13/14-tile inputs rather than being labelled a confirmed defect.
3. **Pass restrictions:** declined-win and declined-pon state is cleared when that player next draws. This needs event-sequence tests, especially when a player claims a meld and does not draw.
4. **Response priority:** the reference checks discard wins before meld claims, then kan/pon/chi. Multiple simultaneous wins are not clearly supported by the current controller; establish whether the game is single-winner or multi-winner before training.
5. **Wall exhaustion:** the reference checks the remaining wall after flower replacement; test the case where replacement draws consume the last tiles.
6. **Draw settlement:** the visible `endRound` only ends the hand and increments the dealer continuation counter; it does not implement tenpai/noten payments. No such payment is assumed in this core until independently confirmed.
7. **Heavenly/earthly/last-tile fan conditions:** the controller's current predicates are implementation shortcuts. Validate them against the intended local rules before making them training targets.

## Implementation policy

Keep every rule in a named function with table-driven tests. Record rule provenance and add a regression test for every confirmed defect. Do not train against unverified settlement behavior.
