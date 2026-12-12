#[path = "src/cli.rs"]
mod cli;
#[path = "src/protocol.rs"]
mod protocol;
fn main() {
    assert_eq!(cli::connect(1.0), Ok(1));
}
