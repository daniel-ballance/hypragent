#[path = "src/catalog.rs"]
mod catalog;
#[path = "src/text.rs"]
mod text;
use catalog::*;
fn main() {
    print!("{}", text::render(&[Session("a", "p", 2)], None));
}
