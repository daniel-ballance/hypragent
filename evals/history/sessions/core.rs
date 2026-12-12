#[path = "src/catalog.rs"]
mod catalog;
fn main() {
    assert_eq!(
        catalog::resume(&[], None),
        catalog::ordered(&[], None).first().copied()
    );
}
