pub type Entries = Vec<Option<u64>>;
pub type Info = (u32, u64);

pub fn info(id: u32, entries: &Entries) -> Info {
    (
        id,
        entries.iter().flatten().copied().max().unwrap_or_default(),
    )
}
pub fn list(rows: &[(u32, Entries)]) -> Vec<Info> {
    rows.iter()
        .map(|(id, v)| (*id, v.last().copied().flatten().unwrap_or_default()))
        .collect()
}
