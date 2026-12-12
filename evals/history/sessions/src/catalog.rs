#[derive(Clone, Copy, Debug, PartialEq)]
pub struct Session(pub &'static str, pub &'static str, pub u64);

pub fn ordered(rows: &[Session], project: Option<&str>) -> Vec<Session> {
    let mut result: Vec<_> = rows
        .iter()
        .copied()
        .filter(|r| project.is_none_or(|p| p == r.1))
        .collect();
    result.sort_by_key(|r| std::cmp::Reverse(r.2));
    result
}
pub fn resume(rows: &[Session], project: Option<&str>) -> Option<Session> {
    rows.iter()
        .copied()
        .filter(|r| project.is_none_or(|p| p == r.1))
        .max_by_key(|r| r.2)
}
