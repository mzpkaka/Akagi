//! Rule primitives for the Yixing Mahjong training environment.
//! This crate intentionally contains no UI, networking, or hidden-opponent state.

pub mod hand;
pub mod scoring;
pub mod tiles;

pub use hand::{is_seven_pairs, is_standard_win, is_winning_hand};
pub use scoring::{
    concealed_honor_triplet_flowers, meld_flowers, pattern_flowers, win_threshold_met,
    MeldKind, SeatWind, WinKind, BASE_POINT,
};
pub use tiles::{full_tile_set, inventory_counts, Flower, Honor, Suit, Tile, TILE_COUNT};
