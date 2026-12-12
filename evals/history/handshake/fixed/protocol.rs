#[derive(Default)]
pub struct Connection {
    ready: bool,
}

impl Connection {
    pub fn initialize(&mut self, offer: f64, binding: &str) -> Result<u32, &'static str> {
        if self.ready {
            return Err("already initialized");
        }
        if !matches!(binding, "modular-agent-acp/1" | "modular-agent-acp/2") {
            return Err("invalid binding");
        }
        if !offer.is_finite() || offer < 1.0 || offer.fract() != 0.0 {
            return Err("unsupported protocol");
        }
        self.ready = true;
        Ok(1)
    }
}
