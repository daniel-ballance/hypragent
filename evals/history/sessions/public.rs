#[path = "src/catalog.rs"]
mod catalog;
#[path = "src/text.rs"]
mod text;
use catalog::*;
fn main() {
    assert_eq!(resume(&[], None), None);
    assert_eq!(text::render(&[], None), "");
}
