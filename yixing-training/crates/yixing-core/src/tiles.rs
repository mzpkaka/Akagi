use std::collections::HashMap;

pub const TILE_COUNT: usize = 144;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum Suit { Man, Pin, Sou }

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum Honor { East, South, West, North, Red, Green, White }

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum Flower { Spring, Summer, Autumn, Winter, Plum, Orchid, Bamboo, Chrysanthemum }

#[derive(Debug, Clone, Copy, PartialEq, Eq, Hash, PartialOrd, Ord)]
pub enum Tile {
    Suited { suit: Suit, rank: u8 },
    Honor(Honor),
    Flower(Flower),
}

impl Tile {
    pub fn is_flower(self) -> bool { matches!(self, Self::Flower(_)) }
    pub fn is_honor(self) -> bool { matches!(self, Self::Honor(_)) }
    pub fn is_dragon(self) -> bool {
        matches!(self, Self::Honor(Honor::Red | Honor::Green | Honor::White))
    }
    pub fn is_wind(self) -> bool {
        matches!(self, Self::Honor(Honor::East | Honor::South | Honor::West | Honor::North))
    }
}

pub fn full_tile_set() -> Vec<Tile> {
    let mut tiles = Vec::with_capacity(TILE_COUNT);
    for suit in [Suit::Man, Suit::Pin, Suit::Sou] {
        for rank in 1..=9 {
            for _ in 0..4 { tiles.push(Tile::Suited { suit, rank }); }
        }
    }
    for honor in [Honor::East, Honor::South, Honor::West, Honor::North,
                  Honor::Red, Honor::Green, Honor::White] {
        for _ in 0..4 { tiles.push(Tile::Honor(honor)); }
    }
    for flower in [Flower::Spring, Flower::Summer, Flower::Autumn, Flower::Winter,
                   Flower::Plum, Flower::Orchid, Flower::Bamboo, Flower::Chrysanthemum] {
        tiles.push(Tile::Flower(flower));
    }
    debug_assert_eq!(tiles.len(), TILE_COUNT);
    tiles
}

pub fn inventory_counts(tiles: &[Tile]) -> HashMap<Tile, usize> {
    let mut counts = HashMap::new();
    for &tile in tiles { *counts.entry(tile).or_insert(0) += 1; }
    counts
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn full_set_has_144_tiles() {
        assert_eq!(full_tile_set().len(), 144);
    }

    #[test]
    fn ordinary_tiles_have_four_copies_and_flowers_one() {
        let counts = inventory_counts(&full_tile_set());
        assert_eq!(counts.len(), 42);
        for (tile, count) in counts {
            assert_eq!(count, if tile.is_flower() { 1 } else { 4 }, "{tile:?}");
        }
    }
}
