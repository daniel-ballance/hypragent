#[path = "src/protocol.rs"]
mod protocol;
fn main() {
    assert_eq!(
        protocol::Connection::default().initialize(1., "modular-agent-acp/1"),
        Ok(1)
    );
}
