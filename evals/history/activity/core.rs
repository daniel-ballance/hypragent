#[path = "src/metadata.rs"]
mod metadata;
fn main() {
    assert_eq!(
        metadata::list(&[(1, vec![])]),
        vec![metadata::info(1, &vec![])]
    );
}
