//! Deterministic wall and initial-deal primitives for Yixing Mahjong.
 //!
 //! This crate deliberately separates live-wall draws from replacement draws.
 //! The replacement end is configurable because the exact local table rule must
 //! be verified before the full round engine is implemented.

use yixing_core::{full_tile_set, Flower, Tile};

/// Which end of the remaining wall supplies a flower replacement.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ReplacementEnd {
    Front,
    Back,
}

/// A wall with a stable order. Draws from opposite ends never overlap.
#[derive(Debug, Clone)]
pub struct Wall {
    tiles: Vec<Tile>,
    front: usize,
    back: usize,
    replacement_end: ReplacementEnd,
}

impl Wall {
    pub fn shuffled(seed: u64, replacement_end: ReplacementEnd) -> Self {
        let mut tiles = full_tile_set();
        let mut rng = SplitMix64::new(seed);
        for i in (1..tiles.len()).rev() {
            let j = (rng.next_u64() % (i as u64 + 1)) as usize;
            tiles.swap(i, j);
        }
        let back = tiles.len();
        Self { tiles, front: 0, back, replacement_end }
    }

    /// Construct a wall in a known order, useful for fixtures and replay tests.
    pub fn from_ordered_tiles(tiles: Vec<Tile>, replacement_end: ReplacementEnd) -> Self {
        let back = tiles.len();
        Self { tiles, front: 0, back, replacement_end }
    }

    pub fn remaining(&self) -> usize {
        self.back.saturating_sub(self.front)
    }

    pub fn is_empty(&self) -> bool {
        self.remaining() == 0
    }

    /// Draw the next ordinary tile from the live end.
    pub fn draw_live(&mut self) -> Option<Tile> {
        if self.is_empty() { return None; }
        let tile = self.tiles[self.front];
        self.front += 1;
        Some(tile)
    }

    /// Draw a flower replacement from the configured end.
    pub fn draw_replacement(&mut self) -> Option<Tile> {
        if self.is_empty() { return None; }
        match self.replacement_end {
            ReplacementEnd::Front => {
                let tile = self.tiles[self.front];
                self.front += 1;
                Some(tile)
            }
            ReplacementEnd::Back => {
                self.back -= 1;
                Some(self.tiles[self.back])
            }
        }
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PlayerDeal {
    /// Concealed non-flower tiles.
    pub hand: Vec<Tile>,
    /// Flowers exposed during the initial deal, including replacement chains.
    pub flowers: Vec<Flower>,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct InitialDeal {
    pub players: [PlayerDeal; 4],
    pub dealer: usize,
    /// Remaining wall after all initial tiles and flower replacements.
    pub wall_remaining: usize,
}

/// Deal thirteen tiles to every seat, then one extra tile to the dealer.
/// Flowers are exposed immediately and replaced from the configured wall end.
pub fn deal_initial(seed: u64, dealer: usize, replacement_end: ReplacementEnd) -> InitialDeal {
    assert!(dealer < 4, "dealer seat must be in 0..4");
    let mut wall = Wall::shuffled(seed, replacement_end);
    let mut players: [PlayerDeal; 4] = std::array::from_fn(|_| PlayerDeal {
        hand: Vec::with_capacity(14),
        flowers: Vec::new(),
    });

    for _ in 0..13 {
        for seat in 0..4 {
            draw_into_player(&mut wall, &mut players[seat]);
        }
    }
    draw_into_player(&mut wall, &mut players[dealer]);

    InitialDeal { players, dealer, wall_remaining: wall.remaining() }
}

fn draw_into_player(wall: &mut Wall, player: &mut PlayerDeal) {
    let Some(mut tile) = wall.draw_live() else { return; };
    loop {
        match tile {
            Tile::Flower(flower) => {
                player.flowers.push(flower);
                let Some(replacement) = wall.draw_replacement() else { return; };
                tile = replacement;
            }
            _ => {
                player.hand.push(tile);
                return;
            }
        }
    }
}

/// Small, fully specified PRNG so seeded shuffles are reproducible without
/// platform RNG dependencies.
struct SplitMix64 {
    state: u64,
}

impl SplitMix64 {
    fn new(seed: u64) -> Self { Self { state: seed } }

    fn next_u64(&mut self) -> u64 {
        self.state = self.state.wrapping_add(0x9E37_79B9_7F4A_7C15);
        let mut z = self.state;
        z = (z ^ (z >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
        z = (z ^ (z >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
        z ^ (z >> 31)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::collections::VecDeque;
    use yixing_core::{inventory_counts, Honor, Suit};

    #[test]
    fn same_seed_produces_same_initial_deal() {
        let a = deal_initial(123456, 0, ReplacementEnd::Back);
        let b = deal_initial(123456, 0, ReplacementEnd::Back);
        assert_eq!(a, b);
    }

    #[test]
    fn initial_deal_has_thirteen_each_and_fourteen_for_dealer() {
        let deal = deal_initial(7, 2, ReplacementEnd::Back);
        for (seat, player) in deal.players.iter().enumerate() {
            assert_eq!(player.hand.len(), if seat == 2 { 14 } else { 13 });
            assert!(player.hand.iter().all(|tile| !tile.is_flower()));
        }
        assert_eq!(deal.dealer, 2);
    }

    #[test]
    fn wall_draws_from_opposite_ends_without_overlap() {
        let tiles = vec![
            Tile::Suited { suit: Suit::Man, rank: 1 },
            Tile::Suited { suit: Suit::Man, rank: 2 },
            Tile::Honor(Honor::East),
        ];
        let mut wall = Wall::from_ordered_tiles(tiles, ReplacementEnd::Back);
        assert_eq!(wall.draw_live(), Some(Tile::Suited { suit: Suit::Man, rank: 1 }));
        assert_eq!(wall.draw_replacement(), Some(Tile::Honor(Honor::East)));
        assert_eq!(wall.draw_live(), Some(Tile::Suited { suit: Suit::Man, rank: 2 }));
        assert_eq!(wall.draw_live(), None);
        assert_eq!(wall.remaining(), 0);
    }

    #[test]
    fn flowers_are_replaced_and_never_enter_concealed_hand() {
        let mut ordered = VecDeque::new();
        ordered.push_back(Tile::Flower(Flower::Spring));
        for _ in 0..52 {
            ordered.push_back(Tile::Suited { suit: Suit::Man, rank: 1 });
        }
        let mut wall = Wall::from_ordered_tiles(ordered.into(), ReplacementEnd::Back);
        let mut player = PlayerDeal { hand: Vec::new(), flowers: Vec::new() };
        draw_into_player(&mut wall, &mut player);
        assert_eq!(player.flowers, vec![Flower::Spring]);
        assert_eq!(player.hand, vec![Tile::Suited { suit: Suit::Man, rank: 1 }]);
    }

    #[test]
    fn dealt_tiles_and_flowers_are_part_of_the_original_inventory() {
        let deal = deal_initial(99, 1, ReplacementEnd::Back);
        let mut dealt = Vec::new();
        for player in &deal.players {
            dealt.extend(player.hand.iter().copied());
            dealt.extend(player.flowers.iter().copied().map(Tile::Flower));
        }
        let counts = inventory_counts(&dealt);
        assert!(counts.values().all(|count| *count <= 4));
        assert_eq!(dealt.iter().filter(|tile| tile.is_flower()).count(),
            deal.players.iter().map(|player| player.flowers.len()).sum());
    }
}
