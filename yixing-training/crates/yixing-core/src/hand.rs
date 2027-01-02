use crate::tiles::{Honor, Suit, Tile};

/// Exact seven-pairs completion: seven distinct tile types, each exactly twice,
/// and no exposed melds. A four-of-a-kind is not two different pairs.
pub fn is_seven_pairs(hand: &[Tile], meld_count: usize) -> bool {
    if meld_count != 0 || hand.len() != 14 { return false; }
    let mut counts = [0u8; 34];
    for &tile in hand {
        let Some(i) = tile_index(tile) else { return false; };
        counts[i] += 1;
    }
    counts.iter().filter(|&&n| n == 2).count() == 7
        && counts.iter().all(|&n| n == 0 || n == 2)
}

/// Exact standard four-sets-and-a-pair completion for the concealed portion.
/// `meld_count` is the number of already exposed sets (0..=4).
pub fn is_standard_win(hand: &[Tile], meld_count: usize) -> bool {
    if meld_count > 4 { return false; }
    let sets_needed = 4 - meld_count;
    if hand.len() != sets_needed * 3 + 2 { return false; }
    let mut counts = [0u8; 34];
    for &tile in hand {
        let Some(i) = tile_index(tile) else { return false; };
        counts[i] += 1;
        if counts[i] > 4 { return false; }
    }
    for i in 0..34 {
        if counts[i] >= 2 {
            counts[i] -= 2;
            if can_form_sets(&mut counts, sets_needed) { return true; }
            counts[i] += 2;
        }
    }
    false
}

pub fn is_winning_hand(hand: &[Tile], meld_count: usize) -> bool {
    is_standard_win(hand, meld_count) || is_seven_pairs(hand, meld_count)
}

fn can_form_sets(counts: &mut [u8; 34], sets_left: usize) -> bool {
    let Some(i) = counts.iter().position(|&n| n > 0) else {
        return sets_left == 0;
    };
    if sets_left == 0 { return false; }

    if counts[i] >= 3 {
        counts[i] -= 3;
        if can_form_sets(counts, sets_left - 1) { counts[i] += 3; return true; }
        counts[i] += 3;
    }

    // Tile indices 0..8, 9..17, 18..26 are suited; honors cannot sequence.
    if i < 27 && i % 9 <= 6 && counts[i + 1] > 0 && counts[i + 2] > 0 {
        counts[i] -= 1;
        counts[i + 1] -= 1;
        counts[i + 2] -= 1;
        if can_form_sets(counts, sets_left - 1) {
            counts[i] += 1;
            counts[i + 1] += 1;
            counts[i + 2] += 1;
            return true;
        }
        counts[i] += 1;
        counts[i + 1] += 1;
        counts[i + 2] += 1;
    }
    false
}

fn tile_index(tile: Tile) -> Option<usize> {
    match tile {
        Tile::Suited { suit, rank } if (1..=9).contains(&rank) => {
            let base = match suit { Suit::Man => 0, Suit::Pin => 9, Suit::Sou => 18 };
            Some(base + usize::from(rank - 1))
        }
        Tile::Honor(h) => Some(27 + match h {
            Honor::East => 0, Honor::South => 1, Honor::West => 2, Honor::North => 3,
            Honor::Red => 4, Honor::Green => 5, Honor::White => 6,
        }),
        _ => None,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::tiles::{Honor::*, Suit::*, Tile::*};

    fn m(r: u8) -> Tile { Suited { suit: Man, rank: r } }
    fn p(r: u8) -> Tile { Suited { suit: Pin, rank: r } }
    fn s(r: u8) -> Tile { Suited { suit: Sou, rank: r } }
    fn pair(h: crate::tiles::Honor) -> [Tile; 2] { [Honor(h), Honor(h)] }

    #[test]
    fn recognizes_standard_four_sets_and_pair() {
        let mut hand = vec![m(1),m(2),m(3), p(1),p(2),p(3), s(1),s(2),s(3), s(7),s(8),s(9)];
        hand.extend(pair(East));
        assert!(is_standard_win(&hand, 0));
        assert!(is_winning_hand(&hand, 0));
    }

    #[test]
    fn recognizes_strict_seven_pairs() {
        let mut hand = vec![m(1),m(1),m(2),m(2),p(3),p(3),p(4),p(4),s(5),s(5),s(6),s(6)];
        hand.extend(pair(White));
        assert!(is_seven_pairs(&hand, 0));
    }

    #[test]
    fn four_identical_tiles_cannot_be_split_into_two_seven_pairs() {
        let mut hand = vec![m(1),m(1),m(1),m(1),m(2),m(2),p(3),p(3),p(4),p(4),s(5),s(5)];
        hand.extend(pair(White));
        assert!(!is_seven_pairs(&hand, 0));
    }

    #[test]
    fn flowers_are_not_part_of_a_winning_hand() {
        let mut hand = vec![m(1),m(2),m(3), p(1),p(2),p(3), s(1),s(2),s(3), s(7),s(8),s(9)];
        hand.extend(pair(East));
        hand.push(Flower(crate::tiles::Flower::Spring));
        assert!(!is_standard_win(&hand, 0));
    }

    #[test]
    fn validates_concealed_length_when_melds_exist() {
        let hand = vec![m(1),m(2),m(3), p(1),p(2),p(3), s(7),s(8),s(9), Honor(East),Honor(East)];
        assert!(is_standard_win(&hand, 1));
        assert!(!is_standard_win(&hand, 0));
    }
}
