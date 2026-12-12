#[path = "src/metadata.rs"]
mod metadata;
#[path = "src/store.rs"]
mod store;
use metadata::*;
fn main() {
    let rows = [
        (5, vec![Some(9), Some(1)]),
        (3, vec![]),
        (1, vec![Some(9), None]),
        (2, vec![None, Some(8)]),
    ];
    let expected = vec![(5, 1), (3, 0), (1, 0), (2, 8)];
    assert_eq!(list(&rows), expected);
    for ((id, v), want) in rows.iter().zip(expected) {
        assert_eq!(info(*id, v), want);
        assert_eq!(store::restore(*id, v), want);
    }
}
