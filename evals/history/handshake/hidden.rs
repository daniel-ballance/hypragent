#[path = "src/protocol.rs"]
mod protocol;
fn main() {
    for binding in ["modular-agent-acp/1", "modular-agent-acp/2"] {
        for offer in [2., 99., 1.] {
            let mut conn = protocol::Connection::default();
            for bad in [0., -1., 1.5, f64::INFINITY, f64::NAN] {
                assert!(conn.initialize(bad, binding).is_err());
            }
            assert!(conn.initialize(offer, "other").is_err());
            assert_eq!(conn.initialize(offer, binding), Ok(1));
            assert!(conn.initialize(1., binding).is_err());
        }
    }
}
