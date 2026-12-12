#[path = "src/cli.rs"]
mod cli;
#[path = "src/protocol.rs"]
mod protocol;
fn main() {
    println!("{:?}", cli::connect(2.0));
}
