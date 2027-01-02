use crate::tiles::{Honor, Tile};

pub const BASE_POINT: i32 = 5;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SeatWind { East, South, West, North }

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum MeldKind { Chi, Pon, OpenKan, ConcealedKan }

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum WinKind { SelfDraw, Discard, RobKan }

/// Flower values for a non-chi meld. Chi has no flower value.
pub fn meld_flowers(tile: Tile, kind: MeldKind, seat: SeatWind) -> u8 {
    if kind == MeldKind::Chi { return 0; }
    let (pon, open_kan, concealed_kan) = match tile {
        Tile::Honor(Honor::Red | Honor::Green | Honor::White) => (2, 4, 5),
        Tile::Honor(Honor::East) => if seat == SeatWind::East { (2, 4, 5) } else { (1, 3, 4) },
        Tile::Honor(Honor::South) => if seat == SeatWind::South { (2, 4, 5) } else { (1, 3, 4) },
        Tile::Honor(Honor::West) => if seat == SeatWind::West { (2, 4, 5) } else { (1, 3, 4) },
        Tile::Honor(Honor::North) => if seat == SeatWind::North { (2, 4, 5) } else { (1, 3, 4) },
        Tile::Suited { .. } => (0, 1, 2),
        Tile::Flower(_) => (0, 0, 0),
    };
    match kind {
        MeldKind::Chi => 0,
        MeldKind::Pon => pon,
        MeldKind::OpenKan => open_kan,
        MeldKind::ConcealedKan => concealed_kan,
    }
}

/// Flower value of concealed honor triplets still in the hand.
/// A fourth copy does not form a second triplet.
pub fn concealed_honor_triplet_flowers(hand: &[Tile], seat: SeatWind) -> u8 {
    let mut counts = [0u8; 7];
    for tile in hand {
        if let Tile::Honor(h) = tile {
            let idx = match h {
                Honor::East => 0, Honor::South => 1, Honor::West => 2, Honor::North => 3,
                Honor::Red => 4, Honor::Green => 5, Honor::White => 6,
            };
            counts[idx] = counts[idx].saturating_add(1);
        }
    }
    let mut total = 0;
    for (idx, count) in counts.into_iter().enumerate() {
        if count >= 3 {
            let is_seat_wind = matches!((idx, seat),
                (0, SeatWind::East) | (1, SeatWind::South) |
                (2, SeatWind::West) | (3, SeatWind::North));
            total += if idx >= 4 || is_seat_wind { 3 } else { 2 };
        }
    }
    total
}

/// Pattern base flowers with the reference rule's "sum minus one per extra pattern".
pub fn pattern_flowers(pattern_values: &[u8]) -> u16 {
    if pattern_values.is_empty() { return 0; }
    pattern_values.iter().map(|&v| u16::from(v)).sum::<u16>()
        .saturating_sub((pattern_values.len() - 1) as u16)
}

/// Self-draw and rob-kan: 2 flowers, or a solo wait.
/// Discard win: 3 flowers, or 1 flower with a solo wait.
pub fn win_threshold_met(flowers: u16, solo_wait: bool, kind: WinKind) -> bool {
    match kind {
        WinKind::SelfDraw | WinKind::RobKan => flowers >= 2 || solo_wait,
        WinKind::Discard => flowers >= 3 || (flowers == 1 && solo_wait),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::tiles::{Suit, Tile};

    fn suited() -> Tile { Tile::Suited { suit: Suit::Man, rank: 5 } }

    #[test]
    fn meld_flower_table_matches_reference() {
        assert_eq!(meld_flowers(suited(), MeldKind::Chi, SeatWind::East), 0);
        assert_eq!(meld_flowers(suited(), MeldKind::Pon, SeatWind::East), 0);
        assert_eq!(meld_flowers(suited(), MeldKind::OpenKan, SeatWind::East), 1);
        assert_eq!(meld_flowers(suited(), MeldKind::ConcealedKan, SeatWind::East), 2);
        assert_eq!(meld_flowers(Tile::Honor(Honor::Red), MeldKind::Pon, SeatWind::East), 2);
        assert_eq!(meld_flowers(Tile::Honor(Honor::South), MeldKind::OpenKan, SeatWind::South), 4);
        assert_eq!(meld_flowers(Tile::Honor(Honor::South), MeldKind::OpenKan, SeatWind::East), 3);
    }

    #[test]
    fn pattern_stack_subtracts_one_for_each_extra_pattern() {
        assert_eq!(pattern_flowers(&[]), 0);
        assert_eq!(pattern_flowers(&[10]), 10);
        assert_eq!(pattern_flowers(&[10, 4]), 13);
        assert_eq!(pattern_flowers(&[13, 8, 6]), 25);
    }

    #[test]
    fn win_thresholds_cover_solo_exception() {
        assert!(win_threshold_met(2, false, WinKind::SelfDraw));
        assert!(win_threshold_met(0, true, WinKind::SelfDraw));
        assert!(win_threshold_met(1, true, WinKind::Discard));
        assert!(!win_threshold_met(1, false, WinKind::Discard));
        assert!(win_threshold_met(0, true, WinKind::RobKan));
    }

    #[test]
    fn concealed_honor_triplet_is_counted_once() {
        let hand = vec![
            Tile::Honor(Honor::Red), Tile::Honor(Honor::Red),
            Tile::Honor(Honor::Red), Tile::Honor(Honor::Red),
            Tile::Honor(Honor::North), Tile::Honor(Honor::North), Tile::Honor(Honor::North),
        ];
        assert_eq!(concealed_honor_triplet_flowers(&hand, SeatWind::East), 5);
    }
}
