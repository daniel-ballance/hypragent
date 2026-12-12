#[path = "src/metadata.rs"]
mod metadata;
#[path = "src/store.rs"]
mod store;
use metadata::*;
fn main() {
    let data = vec![Some(3)];
    assert_eq!(store::restore(4, &data), (4, 3));
    assert_eq!(list(&[(4, data)]), vec![(4, 3)]);
}
