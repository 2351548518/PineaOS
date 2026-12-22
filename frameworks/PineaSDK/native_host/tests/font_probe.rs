//! Standalone on-target tester. Input consists only of generated test labels.
#[path = "../font.rs"]
mod font;
use std::io::{self, BufRead, Write};
use std::time::Instant;

fn main() {
    let mut f = font::Font::new().expect("FreeType or SourceHanSansCN unavailable");
    let mut stream = io::BufWriter::new(io::stdout().lock());
    for row in io::stdin().lock().lines() {
        let row = row.unwrap();
        let mut fields = row.splitn(3, '\t');
        let width = fields.next().unwrap().parse().unwrap();
        let size = fields.next().unwrap().parse().unwrap();
        let label = fields.next().unwrap();
        let begin = Instant::now();
        let (w, h, raw) = f.label(label, width, size).expect("unsupported test case");
        let nanos = begin.elapsed().as_nanos() as u64;
        assert_eq!(raw.len(), (w * h) as usize);
        stream.write_all(&w.to_le_bytes()).unwrap();
        stream.write_all(&h.to_le_bytes()).unwrap();
        stream.write_all(&nanos.to_le_bytes()).unwrap();
        stream.write_all(&raw).unwrap();
    }
    stream.flush().unwrap();
    f.clear();
    assert!(f.label("无效", 0, 16).is_none());
    assert!(f.label("无效", 192, -1).is_none());
    assert!(f.label("无效", 192, i32::MAX).is_none());
}
