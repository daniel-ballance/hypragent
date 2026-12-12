use crate::catalog::{Session, ordered};
pub fn render(rows: &[Session], project: Option<&str>) -> String {
    ordered(rows, project)
        .iter()
        .map(|r| format!("{}  {}\n", r.0, r.1))
        .collect()
}
