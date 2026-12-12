#[path = "src/catalog.rs"]
mod catalog;
#[path = "src/text.rs"]
mod text;
use catalog::*;
fn main() {
    let rows = [
        Session("z", "a b", 3),
        Session("a", "a b", 3),
        Session("c", "p", 4),
        Session("x", "p", 1),
    ];
    assert_eq!(text::render(&rows, None), "c  p\na  a b\nz  a b\nx  p\n");
    assert_eq!(text::render(&rows, Some("a b")), "a  a b\nz  a b\n");
    assert_eq!(resume(&rows, Some("a b")), Some(rows[1]));
    assert_eq!(resume(&[rows[1], rows[0]], None), Some(rows[1]));
    assert_eq!(resume(&rows, Some("missing")), None);
}
