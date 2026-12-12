use crate::protocol::Connection;
pub fn connect(offer: f64) -> Result<u32, &'static str> {
    Connection::default().initialize(offer, "modular-agent-acp/1")
}
