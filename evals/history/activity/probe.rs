#[path = "src/metadata.rs"]
mod metadata;
#[path = "src/store.rs"]
mod store;
use metadata::*;
fn main() {
    println!("{}", store::restore(4, &vec![Some(3), None]).1);
}
