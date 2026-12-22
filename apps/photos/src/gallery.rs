//! Picture and movie library. The renderer owns only the visible frame cache.
//! Indexing and confirmed moves advance in small batches on the UI tick.
use crate::{Action, Canvas, Event, AMBER, BG, DIM, MINT, TEXT};
use std::collections::{BTreeMap, BTreeSet, VecDeque};
use std::fs::{self, Metadata, ReadDir};
use std::io;
use std::path::{Path, PathBuf};
use std::time::{Duration, Instant, SystemTime, UNIX_EPOCH};
#[cfg(unix)]
use std::os::unix::fs::MetadataExt;

const PICTURES: &str = "/maixapp/share/picture";
const MOVIES: &str = "/maixapp/share/video";
const TRASH: &str = ".pineadesk-trash";
const PAGE: usize = 6;
const MAX_ENTRIES: usize = 4096;
const PHOTO_LIMIT: u64 = 16 * 1024 * 1024;
const BUDGET: Duration = Duration::from_millis(4);

#[derive(PartialEq, Eq, Copy, Clone)]
struct Stamp {
    modified: SystemTime,
    len: u64,
    #[cfg(unix)]
    node: (u64, u64),
}

fn stamp(meta: &Metadata) -> Option<Stamp> {
    if !meta.is_file() || meta.len() == 0 {
        return None;
    }
    #[cfg(unix)]
    if meta.nlink() != 1 {
        return None;
    }
    Some(Stamp {
        modified: meta.modified().ok()?,
        len: meta.len(),
        #[cfg(unix)]
        node: (meta.dev(), meta.ino()),
    })
}

fn real(path: &Path) -> bool {
    path.is_absolute() && fs::canonicalize(path).is_ok_and(|p| p == path)
}

// Camera folders normally contain their capture day. Never use the date of a
// later file transfer to override this. Ungrouped files use modification time.
fn month_days(year: u32, month: u32) -> u32 {
    match month {
        1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
        4 | 6 | 9 | 11 => 30,
        2 => 28 + u32::from(year % 4 == 0 && (year % 100 != 0 || year % 400 == 0)),
        _ => 0,
    }
}

fn folder_day(s: &str) -> Option<u32> {
    let b = s.as_bytes();
    let n: u32 = if b.len() == 8 && b.iter().all(u8::is_ascii_digit) {
        s.parse().ok()?
    } else if b.len() == 10 && s.is_ascii() && matches!(b[4], b'-' | b'_' | b'.') && b[7] == b[4] {
        format!("{}{}{}", &s[..4], &s[5..7], &s[8..]).parse().ok()?
    } else {
        return None;
    };
    let y = n / 10000;
    ((1970..=9999).contains(&y) && (1..=month_days(y, n / 100 % 100)).contains(&(n % 100)))
        .then_some(n)
}

fn fallback_day(when: SystemTime) -> u32 {
    let mut days = (when
        .duration_since(UNIX_EPOCH)
        .unwrap_or_default()
        .as_secs()
        / 86400)
        .min(2_932_896) as u32;
    let mut y = 1970 + (days / 146097) * 400;
    days %= 146097;
    loop {
        let count = 337 + month_days(y, 2);
        if days < count {
            break;
        }
        days -= count;
        y += 1;
    }
    let mut m = 1;
    while days >= month_days(y, m) {
        days -= month_days(y, m);
        m += 1;
    }
    y * 10000 + m * 100 + days + 1
}

fn day_text(day: u32) -> String {
    format!("{} 年 {} 月 {} 日", day / 10000, day / 100 % 100, day % 100)
}

struct Entry {
    path: PathBuf,
    stamp: Stamp,
    day: u32,
    movie: bool,
    trash: bool,
}
impl Entry {
    fn purge(&self) -> io::Result<()> {
        let fail = || io::Error::from(io::ErrorKind::InvalidData);
        let dir = self.path.parent().ok_or_else(fail)?;
        if !self.trash || dir.file_name() != Some(TRASH.as_ref()) || !self.valid() {
            return Err(fail());
        }
        #[cfg(target_os = "linux")]
        {
            use std::os::fd::AsRawFd;
            let folder = fs::File::open(dir)?;
            let fd = PathBuf::from(format!("/proc/self/fd/{}", folder.as_raw_fd()));
            if !folder.metadata()?.is_dir() || fs::read_link(&fd)? != dir {
                return Err(fail());
            }
            let file = fd.join(self.filename());
            if stamp(&fs::symlink_metadata(&file)?) != Some(self.stamp) {
                return Err(fail());
            }
            fs::remove_file(file)
        }
        #[cfg(not(target_os = "linux"))]
        fs::remove_file(&self.path)
    }
    fn filename(&self) -> &str {
        self.path.file_name().and_then(|s| s.to_str()).unwrap_or("")
    }
    fn valid(&self) -> bool {
        real(&self.path)
            && fs::symlink_metadata(&self.path)
                .ok()
                .and_then(|m| stamp(&m))
                == Some(self.stamp)
    }
    fn size(&self) -> String {
        let n = self.stamp.len;
        if n >= 1024 * 1024 {
            format!("{:.1} MB", n as f64 / 1048576.)
        } else {
            format!("{} KB", n.div_ceil(1024))
        }
    }
    fn move_item(&self) -> io::Result<()> {
        let fail = || io::Error::from(io::ErrorKind::InvalidData);
        let parent = self.path.parent().ok_or_else(fail)?;
        if !self.valid() {
            return Err(fail());
        }
        let dest = if self.trash {
            if parent.file_name() != Some(TRASH.as_ref()) {
                return Err(fail());
            }
            parent.parent().ok_or_else(fail)?.to_owned()
        } else {
            let d = parent.join(TRASH);
            let mut builder = fs::DirBuilder::new();
            #[cfg(unix)]
            {
                use std::os::unix::fs::DirBuilderExt;
                builder.mode(0o700);
            }
            match builder.create(&d) {
                Ok(()) => (),
                Err(e) if e.kind() == io::ErrorKind::AlreadyExists => (),
                Err(e) => return Err(e),
            }
            d
        };
        if !real(&dest) || !dest.is_dir() {
            return Err(fail());
        }
        move_no_replace(self, &dest)
    }
}

// Binding the two directories to open file descriptors avoids following a
// swapped trash directory. RENAME_NOREPLACE never overwrites a second copy.
#[cfg(target_os = "linux")]
fn move_no_replace(item: &Entry, dest: &Path) -> io::Result<()> {
    use std::os::fd::AsRawFd;
    use std::ffi::{CString, c_char, c_int};
    unsafe extern "C" {
        fn renameat2(
            oldfd: c_int,
            oldname: *const c_char,
            newfd: c_int,
            newname: *const c_char,
            flags: u32,
        ) -> c_int;
    }
    let fail = || io::Error::from(io::ErrorKind::InvalidData);
    let dir = |path: &Path| -> io::Result<_> {
        let f = fs::File::open(path)?;
        let fd_path = PathBuf::from(format!("/proc/self/fd/{}", f.as_raw_fd()));
        if !f.metadata()?.is_dir() || fs::read_link(&fd_path)? != path {
            return Err(fail());
        }
        Ok((f, fd_path))
    };
    let (src, src_path) = dir(item.path.parent().ok_or_else(fail)?)?;
    let (dst, _) = dir(dest)?;
    let name = CString::new(item.filename()).map_err(|_| fail())?;
    if stamp(&fs::symlink_metadata(src_path.join(item.filename()))?) != Some(item.stamp) {
        return Err(fail());
    }
    // Both files and the NUL-terminated name live through this call.
    if unsafe {
        renameat2(
            src.as_raw_fd(),
            name.as_ptr(),
            dst.as_raw_fd(),
            name.as_ptr(),
            1,
        )
    } == 0
    {
        Ok(())
    } else {
        Err(io::Error::last_os_error())
    }
}

#[cfg(windows)]
fn move_no_replace(item: &Entry, dest: &Path) -> io::Result<()> {
    // Hard links fail on a collision. Only remove the source after linking it.
    fs::hard_link(&item.path, dest.join(item.filename()))?;
    fs::remove_file(&item.path)
}
#[cfg(not(any(windows, target_os = "linux")))]
fn move_no_replace(_: &Entry, _: &Path) -> io::Result<()> {
    Err(io::ErrorKind::Unsupported.into())
}

#[derive(Clone, Copy, Default)]
struct Folder {
    depth: u8,
    movie: bool,
    day: Option<u32>,
    trash: bool,
}

struct Scan {
    queue: VecDeque<(PathBuf, Folder)>,
    current: Option<(ReadDir, Folder)>,
    visited: usize,
    skipped: usize,
}
impl Scan {
    fn new(roots: &[PathBuf; 2]) -> Self {
        let queue = roots
            .iter()
            .enumerate()
            .map(|(i, p)| {
                (
                    p.clone(),
                    Folder {
                        movie: i == 1,
                        ..Folder::default()
                    },
                )
            })
            .collect();
        Self {
            queue,
            current: None,
            visited: 0,
            skipped: 0,
        }
    }
    fn advance(&mut self, items: &mut Vec<Entry>) -> bool {
        let start = Instant::now();
        for _ in 0..192 {
            if self.visited >= MAX_ENTRIES {
                return true;
            }
            if start.elapsed() >= BUDGET {
                return false;
            }
            let Some((entries, folder)) = self.current.as_mut() else {
                let Some((path, folder)) = self.queue.pop_front() else {
                    return true;
                };
                if real(&path) {
                    if let Ok(dir) = fs::read_dir(path) {
                        self.current = Some((dir, folder));
                    }
                }
                continue;
            };
            let Some(next) = entries.next() else {
                self.current = None;
                continue;
            };
            self.visited += 1;
            let Ok(entry) = next else {
                continue;
            };
            let name = entry.file_name();
            let Some(s) = name.to_str() else {
                continue;
            };
            if s.chars().any(char::is_control) || (s.starts_with('.') && s != TRASH) {
                continue;
            }
            let Ok(ft) = entry.file_type() else {
                continue;
            };
            if ft.is_dir() && !folder.trash {
                if folder.depth < 3 || s == TRASH {
                    self.queue.push_back((
                        entry.path(),
                        Folder {
                            day: folder_day(s).or(folder.day),
                            depth: folder.depth + 1,
                            movie: folder.movie,
                            trash: s == TRASH,
                        },
                    ));
                }
                continue;
            }
            if !ft.is_file() {
                continue;
            }
            let ext = s.rsplit_once('.').map(|(_, x)| x).unwrap_or("");
            if !(if folder.movie {
                ext.eq_ignore_ascii_case("mp4")
            } else {
                ["jpg", "jpeg", "png", "bmp"]
                    .iter()
                    .any(|x| ext.eq_ignore_ascii_case(x))
            }) {
                continue;
            }
            let Some(st) = entry.metadata().ok().and_then(|m| stamp(&m)) else {
                continue;
            };
            if !folder.movie && st.len > PHOTO_LIMIT {
                self.skipped += 1;
                continue;
            }
            items.push(Entry {
                path: entry.path(),
                stamp: st,
                day: folder.day.unwrap_or_else(|| fallback_day(st.modified)),
                movie: folder.movie,
                trash: folder.trash,
            });
        }
        false
    }
}

// Query the same bounded index that backs the album grid. Never open a
// thumbnail or disclose adjacent names to the caller. A file existing under
// picture/ alone does not imply that the gallery can enumerate it.
fn indexed(roots: &[PathBuf; 2], target: &Path, wanted: Stamp) -> bool {
    let mut scan = Scan::new(roots);
    let mut entries = Vec::new();
    let start = Instant::now();
    while start.elapsed() < Duration::from_millis(600) {
        let finished = scan.advance(&mut entries);
        if entries
            .iter()
            .any(|e| !e.trash && !e.movie && e.path == target && e.stamp == wanted && e.valid())
        {
            return true;
        }
        if finished {
            break;
        }
        entries.clear();
    }
    false
}

/// # Safety
/// The caller provides a readable UTF-8 buffer of len bytes for the duration of the call.
#[cfg(unix)]
#[no_mangle]
pub unsafe extern "C" fn pd_has_photo63(
    name: *const u8,
    len: usize,
    dev: u64,
    ino: u64,
    size: u64,
    ns: u64,
) -> i32 {
    if name.is_null() || len == 0 || len > 100 {
        return 0;
    }
    let Ok(rel) = std::str::from_utf8(std::slice::from_raw_parts(name, len)) else {
        return 0;
    };
    let roots = [PathBuf::from(PICTURES), PathBuf::from(MOVIES)];
    let target = roots[0].join(rel);
    if !target.starts_with(&roots[0]) || !real(&target) {
        return 0;
    }
    let Some(modified) = UNIX_EPOCH.checked_add(Duration::from_nanos(ns)) else {
        return 0;
    };
    indexed(
        &roots,
        &target,
        Stamp {
            modified,
            len: size,
            node: (dev, ino),
        },
    ) as i32
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Kind {
    All,
    Photo,
    Video,
    Trash,
}
const FILTERS: [(Kind, &str); 4] = [
    (Kind::All, "全部"),
    (Kind::Photo, "照片"),
    (Kind::Video, "视频"),
    (Kind::Trash, "回收站"),
];

#[derive(Clone, Copy, PartialEq, Eq)]
enum Player {
    Ready,
    Starting,
    Playing,
    Paused,
    Ended,
    Failed,
    Unsupported,
}
#[derive(Clone, Copy, PartialEq, Eq)]
enum Audio {
    None,
    Ready,
    Muted,
    Unavailable,
}
impl Player {
    fn active(self) -> bool {
        matches!(
            self,
            Self::Starting | Self::Playing | Self::Paused | Self::Ended
        )
    }
}
struct Page {
    start: usize,
    end: usize,
    day: u32,
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum Operation {
    Recycle,
    Restore,
    Purge,
}

struct MoveJob {
    op: Operation,
    jobs: Vec<usize>,
    total: usize,
    failed: usize,
}

pub struct Gallery {
    roots: [PathBuf; 2],
    scan: Option<Scan>,
    // A one-shot camera handoff has no filesystem key and no library scan.
    single_capture: bool,
    items: Vec<Entry>,
    filter: Kind,
    visible: Vec<usize>,
    pages: Vec<Page>,
    page: usize,
    detail: Option<usize>,
    full: bool,
    zoom: bool,
    controls: bool,
    oldest: bool,
    purge_requested: bool,
    undo: BTreeMap<PathBuf, Stamp>,
    selecting: bool,
    marked: BTreeSet<usize>,
    confirm: bool,
    moving: Option<MoveJob>,
    message: String,
    player: Player,
    audio: Audio,
    pos: i32,
    retries: u8,
    retry_at: Option<u64>,
    when: u64,
}

impl Gallery {
    pub fn new() -> Self {
        Self::with_roots([PICTURES.into(), MOVIES.into()])
    }

    fn with_roots(roots: [PathBuf; 2]) -> Self {
        Self {
            scan: Some(Scan::new(&roots)),
            roots,
            single_capture: false,
            items: Vec::new(),
            filter: Kind::All,
            visible: Vec::new(),
            pages: Vec::new(),
            page: 0,
            detail: None,
            full: false,
            zoom: false,
            controls: true,
            oldest: false,
            purge_requested: false,
            undo: BTreeMap::new(),
            selecting: false,
            marked: BTreeSet::new(),
            confirm: false,
            moving: None,
            message: String::new(),
            player: Player::Ready,
            audio: Audio::None,
            pos: 0,
            retries: 0,
            retry_at: None,
            when: 0,
        }
    }
    fn reload(&mut self) {
        self.pages.clear();
        self.items.clear();
        self.visible.clear();
        self.scan = Some(Scan::new(&self.roots));
        self.detail = None;
        self.full = false;
        self.cancel_selection();
    }
    fn apply_filter(&mut self) {
        self.pages.clear();
        self.visible.clear();
        for (i, item) in self.items.iter().enumerate() {
            let show = match self.filter {
                Kind::All => !item.trash,
                Kind::Photo => !item.trash && !item.movie,
                Kind::Video => !item.trash && item.movie,
                Kind::Trash => item.trash,
            };
            if !show {
                continue;
            }
            let n = self.visible.len();
            if self
                .pages
                .last()
                .is_none_or(|p| p.day != item.day || p.end - p.start == PAGE)
            {
                self.pages.push(Page {
                    start: n,
                    end: n,
                    day: item.day,
                });
            }
            self.visible.push(i);
            self.pages.last_mut().unwrap().end = n + 1;
        }
        self.page = self.page.min(self.pages.len().saturating_sub(1));
    }
    fn current(&self) -> Option<&Entry> {
        self.items.get(*self.visible.get(self.detail?)?)
    }
    fn cancel_selection(&mut self) {
        self.purge_requested = false;
        self.confirm = false;
        self.selecting = false;
        self.marked.clear();
    }
    fn cancel_confirm(&mut self) {
        self.purge_requested = false;
        self.confirm = false;
        if !self.selecting {
            self.marked.clear();
        }
    }
    fn stop(&mut self) -> Action {
        let active = self.player.active() || self.retry_at.is_some();
        self.player = Player::Ready;
        self.audio = Audio::None;
        self.retries = 0;
        self.retry_at = None;
        self.pos = 0;
        if active {
            Action::Request("video_stop".into(), String::new())
        } else {
            Action::Redraw
        }
    }
    fn tick(&mut self, ms: u64) -> Action {
        self.when = ms;
        if let Some(job) = &mut self.moving {
            let start = Instant::now();
            for _ in 0..16 {
                if start.elapsed() >= BUDGET {
                    break;
                }
                if let Some(index) = job.jobs.pop() {
                    let item = &self.items[index];
                    let result = match job.op {
                        Operation::Purge => item.purge(),
                        Operation::Recycle if !item.trash => item.move_item(),
                        Operation::Restore if item.trash => item.move_item(),
                        _ => Err(io::ErrorKind::InvalidInput.into()),
                    };
                    if result.is_err() {
                        job.failed += 1;
                    } else if job.op == Operation::Recycle {
                        let saved = item
                            .path
                            .parent()
                            .unwrap()
                            .join(TRASH)
                            .join(item.filename());
                        self.undo.insert(saved, item.stamp);
                    } else {
                        self.undo.remove(&item.path);
                    }
                } else {
                    let verb = match job.op {
                        Operation::Restore => "已还原",
                        Operation::Recycle => "已移到回收站",
                        Operation::Purge => "已彻底删除",
                    };
                    self.message = if job.failed == 0 {
                        format!("{} {} 项", verb, job.total)
                    } else {
                        format!(
                            "成功 {} 项，{} 项冲突或已更改",
                            job.total - job.failed,
                            job.failed
                        )
                    };
                    self.moving = None;
                    self.reload();
                    break;
                }
            }
            return Action::Redraw;
        }
        if let Some(scan) = &mut self.scan {
            if !scan.advance(&mut self.items) {
                return Action::None;
            }
            if self.message.is_empty() {
                if scan.visited >= MAX_ENTRIES {
                    self.message = "目录较大，仅显示部分文件".into();
                } else if scan.skipped > 0 {
                    self.message = format!("已跳过 {} 张超大照片", scan.skipped);
                }
            }
            self.items.sort_unstable_by(|a, b| {
                b.day
                    .cmp(&a.day)
                    .then_with(|| b.stamp.modified.cmp(&a.stamp.modified))
                    .then_with(|| b.path.cmp(&a.path))
            });
            if self.oldest {
                self.items.reverse();
            }
            if !self.undo.is_empty() {
                let mut live = BTreeMap::new();
                for item in self.items.iter().filter(|i| i.trash) {
                    if self.undo.get(&item.path) == Some(&item.stamp) {
                        live.insert(item.path.clone(), item.stamp);
                    }
                }
                self.undo = live;
            }
            self.apply_filter();
            self.scan = None;
            return Action::Redraw;
        }
        if self.retry_at.is_some_and(|due| ms >= due) {
            self.retry_at = None;
            return self.play();
        }
        Action::None
    }
    fn play(&mut self) -> Action {
        let Some(item) = self.current().filter(|f| f.movie) else {
            return Action::None;
        };
        if !item.valid() {
            self.player = Player::Failed;
            self.retry_at = None;
            return Action::Redraw;
        }
        let path = item.path.to_string_lossy().into_owned();
        self.player = Player::Starting;
        self.audio = Audio::None;
        self.pos = 0;
        Action::Request("video_play".into(), path)
    }
    fn toggle(&mut self) -> Action {
        match self.player {
            Player::Playing => Action::Request("video_pause".into(), String::new()),
            Player::Paused => Action::Request("video_resume".into(), String::new()),
            Player::Starting | Player::Unsupported => Action::None,
            _ => {
                self.retries = 0;
                self.retry_at = None;
                self.play()
            }
        }
    }
    fn seek(&mut self, x: i32) -> Action {
        if !matches!(self.player, Player::Playing | Player::Paused) {
            return Action::None;
        }
        let amount = ((x.clamp(40, 600) - 40) * 1000 + 280) / 560;
        self.pos = amount;
        Action::Request("video_seek".into(), amount.to_string())
    }
    fn data(&mut self, key: &str, value: &str) -> Action {
        if !self.player.active() || self.retry_at.is_some() {
            return Action::None;
        }
        if key == "video_audio" {
            self.audio = match value {
                "ready" => Audio::Ready,
                "muted" => Audio::Muted,
                "unavailable" => Audio::Unavailable,
                "none" => Audio::None,
                _ => return Action::None,
            };
            return Action::Redraw;
        }
        if key == "video_pos" {
            if let Ok(pos) = value.parse::<i32>() {
                let pos = pos.clamp(0, 1000);
                if self.pos != pos {
                    self.pos = pos;
                    return Action::Redraw;
                }
            }
            return Action::None;
        }
        if key != "video_state" {
            return Action::None;
        }
        match value {
            "playing" => self.player = Player::Playing,
            "paused" => self.player = Player::Paused,
            "ended" => {
                self.pos = 1000;
                self.player = Player::Ended;
            }
            "unsupported" => self.player = Player::Unsupported,
            "error" if self.retries < 3 => {
                self.retries += 1;
                self.retry_at = Some(self.when.saturating_add(240 * self.retries as u64));
                self.player = Player::Starting;
            }
            "error" => self.player = Player::Failed,
            _ => return Action::None,
        }
        Action::Redraw
    }

    fn back(&mut self) -> Action {
        self.message.clear();
        if self.moving.is_some() {
            return Action::None;
        }
        if self.scan.is_some() {
            return Action::Home;
        }
        if self.confirm {
            self.cancel_confirm();
        } else if self.selecting {
            self.cancel_selection();
        } else if self.full && self.current().is_some_and(|f| f.movie) {
            self.full = false;
        } else if self.detail.take().is_some() {
            self.full = false;
            return self.stop();
        } else if self.filter != Kind::All {
            self.filter = Kind::All;
            self.page = 0;
            self.apply_filter();
        } else {
            return Action::Home;
        }
        Action::Redraw
    }
    fn show(&mut self, index: usize) -> Action {
        if index >= self.visible.len() || self.detail == Some(index) {
            return Action::None;
        }
        let action = self.stop();
        if self.detail.is_none() {
            self.full = !self.items[self.visible[index]].movie;
        }
        self.controls = true;
        self.zoom = false;
        self.detail = Some(index);
        self.page = self.pages.partition_point(|p| p.end <= index);
        action
    }
    fn step(&mut self, by: isize) -> Action {
        if let Some(i) = self.detail {
            self.show(i.saturating_add_signed(by))
        } else {
            let new = self.page.saturating_add_signed(by);
            if self.page == new || new >= self.pages.len() {
                return Action::None;
            }
            self.page = new;
            Action::Redraw
        }
    }
    fn slot(&self, x: i32, y: i32) -> Option<usize> {
        if !(18..622).contains(&x) || !(145..385).contains(&y) {
            return None;
        }
        let x = x - 18;
        let y = y - 145;
        if x % 205 >= 194 || y % 125 >= 115 {
            return None;
        }
        let page = self.pages.get(self.page)?;
        let i = page.start + (y as usize / 125) * 3 + (x as usize / 205);
        (i < page.end).then_some(i)
    }
    fn select(&mut self, slot: usize) {
        self.selecting = true;
        let id = self.visible[slot];
        if !self.marked.remove(&id) {
            self.marked.insert(id);
        }
    }
    fn queue(&mut self, op: Operation) -> Action {
        if self.marked.is_empty() {
            return Action::None;
        }
        if op == Operation::Recycle {
            self.undo.clear();
        }
        self.moving = Some(MoveJob {
            op,
            jobs: self.marked.iter().copied().collect(),
            total: self.marked.len(),
            failed: 0,
        });
        self.cancel_selection();
        Action::Redraw
    }
    fn confirm_tap(&mut self, x: i32, y: i32) -> Action {
        if !(271..339).contains(&y) {
            return Action::None;
        }
        if (90..306).contains(&x) {
            self.cancel_confirm();
        } else if (334..550).contains(&x) && !self.purge_requested {
            return self.queue(if self.filter == Kind::Trash {
                Operation::Restore
            } else {
                Operation::Recycle
            });
        } else {
            return Action::None;
        }
        Action::Redraw
    }
    fn grid_tap(&mut self, x: i32, y: i32) -> Action {
        if self.scan.is_some() {
            return Action::None;
        }
        if (16..80).contains(&y) && (277..434).contains(&x) {
            if self.selecting && self.filter == Kind::Trash && !self.marked.is_empty() {
                self.confirm = true;
                self.purge_requested = true;
                return Action::Redraw;
            }
            if !self.selecting && !self.undo.is_empty() {
                for (id, item) in self.items.iter().enumerate() {
                    if item.trash && self.undo.get(&item.path) == Some(&item.stamp) {
                        self.marked.insert(id);
                    }
                }
                return self.queue(Operation::Restore);
            }
        }
        if (16..80).contains(&y) && (448..624).contains(&x) {
            if self.selecting {
                if self.marked.is_empty() {
                    return Action::None;
                }
                self.confirm = true;
                return Action::Redraw;
            }
            self.oldest = !self.oldest;
            self.items.reverse();
            self.page = 0;
            self.apply_filter();
            return Action::Redraw;
        }
        if self.scan.is_some() {
            return Action::None;
        }
        if (87..135).contains(&y) {
            if self.selecting {
                if (18..201).contains(&x) {
                    if let Some(page) = self.pages.get(self.page) {
                        self.marked
                            .extend(self.visible[page.start..page.end].iter().copied());
                    }
                } else if (212..400).contains(&x) {
                    self.marked.clear();
                } else if (411..622).contains(&x) {
                    self.cancel_selection();
                }
                return Action::Redraw;
            }
            for (i, &(filter, _)) in FILTERS.iter().enumerate() {
                let left = 18 + 103 * i as i32;
                if (left..left + 97).contains(&x) {
                    self.filter = filter;
                    self.page = 0;
                    self.apply_filter();
                    return Action::Redraw;
                }
            }
            if (430..522).contains(&x) && !self.visible.is_empty() {
                self.selecting = true;
            } else if (530..622).contains(&x) {
                self.reload();
            }
            return Action::Redraw;
        }
        if let Some(i) = self.slot(x, y) {
            if self.selecting {
                self.select(i);
            } else if self.filter == Kind::Trash {
                self.marked.insert(self.visible[i]);
                self.confirm = true;
            } else {
                return self.show(i);
            }
            return Action::Redraw;
        }
        if (396..457).contains(&y) {
            if (18..127).contains(&x) {
                return self.step(-1);
            }
            if (513..622).contains(&x) {
                return self.step(1);
            }
        }
        Action::None
    }
    fn detail_tap(&mut self, x: i32, y: i32) -> Action {
        let movie = self.current().is_some_and(|e| e.movie);
        if self.full && !movie && self.controls && (16..80).contains(&y) {
            if (18..128).contains(&x) {
                return self.back();
            }
            if (138..266).contains(&x) {
                self.full = false;
                return Action::Redraw;
            }
            if (276..433).contains(&x) {
                self.zoom = !self.zoom;
                return Action::Redraw;
            }
        }
        if (!self.full || !movie && self.controls)
            && (448..624).contains(&x)
            && (16..80).contains(&y)
        {
            self.marked.insert(self.visible[self.detail.unwrap()]);
            self.confirm = true;
            return self.stop();
        }
        if movie && self.on_progress(y) {
            return self.seek(x);
        }
        if movie
            && (300..433).contains(&x)
            && (20..72).contains(&y)
            && matches!(self.player, Player::Playing | Player::Paused)
        {
            return match self.audio {
                Audio::Ready => Action::Request("video_mute".into(), "1".into()),
                Audio::Muted => Action::Request("video_mute".into(), "0".into()),
                _ => Action::None,
            };
        }
        if !self.full && (398..458).contains(&y) {
            if (18..151).contains(&x) {
                return self.step(-1);
            }
            if (489..622).contains(&x) {
                return self.step(1);
            }
            if (159..319).contains(&x) && movie {
                return self.toggle();
            }
            if (327..481).contains(&x) || (!movie && (159..327).contains(&x)) {
                self.full = true;
                self.controls = true;
                return Action::Redraw;
            }
        }
        if self.full && movie && y < 78 {
            if x >= 505 {
                self.full = false;
                return Action::Redraw;
            }
            if x < 155 {
                return self.toggle();
            }
        }
        if self.full || (85..=350).contains(&y) {
            if movie {
                return self.toggle();
            }
            if x < 112 {
                return self.step(-1);
            }
            if x >= 528 {
                return self.step(1);
            }
            if self.full {
                self.controls = !self.controls;
            } else {
                self.full = true;
                self.controls = true;
            }
            return Action::Redraw;
        }
        Action::None
    }
    fn on_progress(&self, y: i32) -> bool {
        let center = if self.full { 425 } else { 372 };
        (center - 22..center + 22).contains(&y)
    }

    pub fn event(&mut self, e: &Event) -> Action {
        if self.single_capture {
            return match e {
                Event::Back => Action::Home,
                Event::Tap(16..=113, 8..=51) if self.controls => Action::Home,
                Event::Tap(486..=623, 8..=51) if self.controls => {
                    self.zoom = !self.zoom;
                    Action::Redraw
                }
                Event::Tap(..) => {
                    self.controls = !self.controls;
                    Action::Redraw
                }
                _ => Action::None,
            };
        }
        if matches!(e,Event::Data(key,v) if key=="single_capture" && v=="1") {
            // Construction only queues the two roots. Drop both *before*
            // the first Tick can open a directory or request a thumbnail.
            if self.items.is_empty()
                && self
                    .scan
                    .as_ref()
                    .is_some_and(|s| s.visited == 0 && s.current.is_none() && s.queue.len() == 2)
            {
                self.scan = None;
                self.single_capture = true;
                return Action::Redraw;
            }
            return Action::None;
        }
        match e {
            Event::Tick(ms) => return self.tick(*ms),
            Event::Data(key, value) => return self.data(key, value),
            Event::Back => return self.back(),
            _ => {}
        }
        if self.moving.is_some() {
            return Action::None;
        }
        self.message.clear();
        match *e {
            Event::Tap(x, y) => {
                if self.confirm {
                    return self.confirm_tap(x, y);
                }
                if !self.full && (12..80).contains(&x) && (16..80).contains(&y) {
                    return self.back();
                }
                if self.detail.is_some() {
                    self.detail_tap(x, y)
                } else {
                    self.grid_tap(x, y)
                }
            }
            Event::Hold(x, y)
                if self.confirm
                    && self.purge_requested
                    && self.selecting
                    && self.filter == Kind::Trash
                    && (334..550).contains(&x)
                    && (271..339).contains(&y) =>
            {
                self.queue(Operation::Purge)
            }
            Event::Hold(x, y) if !self.confirm && self.detail.is_none() && self.scan.is_none() => {
                if let Some(i) = self.slot(x, y) {
                    self.select(i);
                    return Action::Redraw;
                }
                Action::None
            }
            Event::Swipe(x, y, dx, dy) if !self.confirm => {
                if !(22..618).contains(&x) || !(24..456).contains(&y) {
                    return Action::None;
                }
                if self.current().is_some_and(|e| e.movie) && self.on_progress(y) {
                    return self.seek(x.saturating_add(dx));
                }
                if dx.unsigned_abs() >= 52 && dx.unsigned_abs() > dy.unsigned_abs() {
                    self.step(if dx < 0 { 1 } else { -1 })
                } else {
                    Action::None
                }
            }
            _ => Action::None,
        }
    }

    fn draw_grid(&self, c: &mut Canvas) {
        let trash = self.filter == Kind::Trash;
        if self.selecting {
            c.header(
                &format!("已选 {} 项", self.marked.len()),
                if trash {
                    "批量还原"
                } else {
                    "移到回收站"
                },
            );
            if trash && !self.marked.is_empty() {
                c.button(277, 19, 157, 57, "彻底删除", false);
            }
        } else {
            c.header(
                &format!("相册    {} 项", self.visible.len()),
                if self.oldest {
                    "最早优先"
                } else {
                    "最新优先"
                },
            );
            if !self.undo.is_empty() && self.scan.is_none() {
                c.button(277, 19, 157, 57, "撤销移入", true);
            }
        }
        if self.scan.is_some() {
            c.card(18, 118, 604, 245);
            c.center(320, 225, "正在整理本地照片和视频", 22, TEXT, 520);
            c.center(320, 272, "可随时返回", 17, DIM, 520);
            return;
        }
        if self.selecting {
            c.button(18, 87, 183, 48, "全选本页", false);
            c.button(212, 87, 188, 48, "清除选择", false);
            c.button(411, 87, 211, 48, "取消多选", false);
        } else {
            for (i, &(filter, label)) in FILTERS.iter().enumerate() {
                c.button(
                    18 + 103 * i as i32,
                    87,
                    97,
                    48,
                    label,
                    self.filter == filter,
                );
            }
            c.button(430, 87, 92, 48, "多选", false);
            c.button(530, 87, 92, 48, "刷新", false);
        }
        let Some(page) = self.pages.get(self.page) else {
            c.card(18, 145, 604, 240);
            c.rect(286, 183, 68, 51, 9, DIM);
            c.rect(289, 186, 62, 45, 7, BG);
            c.circle(304, 199, 5, MINT);
            c.line(291, 221, 310, 207, 3, MINT);
            c.line(310, 207, 322, 216, 3, MINT);
            c.line(322, 216, 337, 201, 3, MINT);
            c.line(337, 201, 347, 214, 3, MINT);
            let (title, hint) = match self.filter {
                Kind::All => ("相册还是空的", "照片和录像会按拍摄日期排在这里"),
                Kind::Photo => ("还没有照片", "拍摄后轻点刷新"),
                Kind::Video => ("还没有视频", "可浏览本机的 MP4 录像"),
                Kind::Trash => ("回收站是空的", "移到这里的文件可以还原"),
            };
            c.center(320, 277, title, 24, TEXT, 554);
            c.center(320, 323, hint, 18, DIM, 554);
            c.center(320, 426, &self.message, 17, MINT, 580);
            return;
        };
        for (slot, &id) in self.visible[page.start..page.end].iter().enumerate() {
            let item = &self.items[id];
            let x = 18 + 205 * (slot as i32 % 3);
            let y = 145 + 125 * (slot as i32 / 3);
            let chosen = self.marked.contains(&id);
            if chosen {
                c.rect(x - 3, y - 3, 200, 121, 15, MINT);
            }
            c.rect(x, y, 194, 115, 12, "#23475A");
            if trash {
                c.center(x + 97, y + 48, item.filename(), 16, TEXT, 177);
                let kind = if item.movie { "视频" } else { "照片" };
                c.center(
                    x + 97,
                    y + 82,
                    &format!("{} · {}", kind, item.size()),
                    14,
                    DIM,
                    177,
                );
            } else if item.valid() {
                c.center(x + 97, y + 58, "暂无预览", 16, DIM, 167);
                c.media(x, y, 194, 115, item.path.to_str().unwrap_or(""), false);
                if item.movie {
                    c.rect(x + 10, y + 74, 58, 32, 15, BG);
                    c.center(x + 39, y + 90, "视频", 15, TEXT, 53);
                }
            } else {
                c.center(x + 97, y + 57, "文件已更改", 16, AMBER, 175);
            }
            if self.selecting {
                c.circle(x + 170, y + 23, 14, BG);
                c.circle(x + 170, y + 23, 11, if chosen { MINT } else { DIM });
                if chosen {
                    c.line(x + 164, y + 23, x + 168, y + 27, 3, BG);
                    c.line(x + 168, y + 27, x + 176, y + 19, 3, BG);
                } else {
                    c.circle(x + 170, y + 23, 8, BG);
                }
            }
        }
        if self.page > 0 {
            c.button(18, 396, 109, 61, "上一页", false);
        }
        if self.page + 1 < self.pages.len() {
            c.button(513, 396, 109, 61, "下一页", false);
        }
        c.center(320, 412, &day_text(page.day), 19, TEXT, 376);
        let summary = if !self.message.is_empty() {
            self.message.clone()
        } else {
            let hint = if self.selecting {
                "可跨页选择"
            } else if trash {
                "点按还原"
            } else {
                "长按多选"
            };
            format!("{} / {}   ·   {}", self.page + 1, self.pages.len(), hint)
        };
        c.center(
            320,
            443,
            &summary,
            16,
            if self.message.is_empty() { DIM } else { MINT },
            376,
        );
    }

    fn draw_detail(&self, c: &mut Canvas, index: usize, item: &Entry) {
        let kind = if item.movie { "视频" } else { "照片" };
        let playable = item.movie
            && matches!(
                self.player,
                Player::Starting | Player::Playing | Player::Paused | Player::Ended
            );
        let valid = playable || item.valid();
        let label = match self.player {
            Player::Playing => "暂停",
            Player::Paused => "继续",
            Player::Starting => "加载中",
            Player::Ended => "重播",
            Player::Failed => "重试",
            Player::Unsupported => "格式不支持",
            Player::Ready => "播放",
        };
        if self.full {
            c.rect(0, 0, 640, 480, 0, "#050F15");
        } else {
            c.header("", "移到回收站");
            c.text(
                94,
                48,
                &format!("{}   {} / {}", kind, index + 1, self.visible.len()),
                23,
                TEXT,
                197,
            );
        }
        let (x, y, w, h) = if self.full {
            (0, 0, 640, 480)
        } else {
            (16, 86, 608, 258)
        };
        if valid {
            c.center(320, y + h / 2, "暂时无法预览", 19, DIM, 542);
            c.media(
                x,
                y,
                w,
                h,
                item.path.to_str().unwrap_or(""),
                self.full && !item.movie && self.zoom,
            );
        } else {
            c.center(320, y + h / 2, "文件已更改，请返回刷新", 19, AMBER, 542);
        }
        if self.full {
            if !item.movie {
                if self.controls {
                    c.button(18, 19, 110, 57, "返回", false);
                    c.button(138, 19, 128, 57, "详情", false);
                    c.button(
                        276,
                        19,
                        157,
                        57,
                        if self.zoom {
                            "适应屏幕"
                        } else {
                            "铺满屏幕"
                        },
                        false,
                    );
                    c.button(448, 19, 174, 57, "移到回收站", false);
                    c.rect(138, 411, 364, 46, 20, BG);
                    c.center(
                        320,
                        434,
                        &format!(
                            "{} / {}   ·   轻点中间隐藏按钮",
                            index + 1,
                            self.visible.len()
                        ),
                        17,
                        TEXT,
                        340,
                    );
                }
                return;
            }
            c.button(507, 20, 115, 52, "缩小", false);
            c.button(18, 20, 136, 52, label, false);
        }
        if item.movie {
            if matches!(self.player, Player::Playing | Player::Paused) {
                match self.audio {
                    Audio::Ready => c.button(300, 20, 133, 52, "静音", false),
                    Audio::Muted => c.button(300, 20, 133, 52, "恢复声音", true),
                    Audio::Unavailable => {
                        c.rect(300, 20, 133, 52, 18, BG);
                        c.center(366, 46, "声音不可用", 16, AMBER, 126);
                    }
                    Audio::None => {}
                }
            }
            let center = if self.full { 425 } else { 372 };
            let thumb = 40 + self.pos * 560 / 1000;
            c.rect(25, center - 19, 590, 38, 19, "#142A37");
            c.rect(40, center - 3, 560, 6, 3, "#587482");
            c.rect(40, center - 3, thumb - 40, 6, 3, MINT);
            c.circle(thumb, center, 9, MINT);
            let note = match self.player {
                Player::Unsupported | Player::Failed => "请检查文件，建议使用 H.264 编码的 MP4",
                Player::Ready => "轻点画面播放",
                Player::Paused => "已暂停",
                Player::Ended => "播放结束",
                Player::Starting if self.retry_at.is_some() => "正在重试",
                _ => "",
            };
            if valid && !note.is_empty() {
                let width = if note.chars().count() > 10 { 458 } else { 155 };
                c.rect(320 - width / 2, y + h / 2 - 23, width, 46, 19, BG);
                c.center(320, y + h / 2, note, 17, TEXT, width - 18);
            }
        } else {
            c.text(22, 371, item.filename(), 16, DIM, 438);
            c.center(547, 371, &item.size(), 15, DIM, 142);
        }
        if !self.full {
            if index > 0 {
                c.button(18, 398, 133, 60, "上一个", false);
            }
            if index + 1 < self.visible.len() {
                c.button(489, 398, 133, 60, "下一个", false);
            }
            if item.movie {
                c.button(159, 398, 160, 60, label, true);
                c.button(327, 398, 154, 60, "全屏", false);
            } else {
                c.button(159, 398, 322, 60, "全屏查看", true);
            }
        }
    }

    pub fn draw(&self, c: &mut Canvas) {
        if self.single_capture {
            c.media(0, 0, 640, 480, "@capture", self.zoom);
            if self.controls {
                c.rect(0, 0, 640, 60, 0, BG);
                c.button(16, 8, 98, 44, "返回", false);
                c.center(320, 30, "相册  ·  刚刚拍摄", 21, TEXT, 314);
                c.button(
                    486,
                    8,
                    138,
                    44,
                    if self.zoom {
                        "适应屏幕"
                    } else {
                        "铺满屏幕"
                    },
                    false,
                );
                if !self.zoom {
                    c.center(320, 444, "轻点照片隐藏按钮", 16, DIM, 320);
                }
            }
            return;
        }
        if let Some(job) = self.moving.as_ref() {
            c.card(58, 132, 524, 200);
            c.center(320, 196, "正在整理文件", 24, TEXT, 470);
            c.center(
                320,
                260,
                &format!("{} / {}", job.total - job.jobs.len(), job.total),
                23,
                MINT,
                470,
            );
        } else if self.confirm {
            let restore = self.filter == Kind::Trash;
            let target = if self.purge_requested {
                "长按彻底删除"
            } else if restore {
                "还原"
            } else {
                "移到回收站"
            };
            let question = if self.purge_requested {
                format!("彻底删除 {} 个文件？", self.marked.len())
            } else if restore {
                format!("还原 {} 个文件？", self.marked.len())
            } else {
                format!("将 {} 个文件移到回收站？", self.marked.len())
            };
            c.card(54, 99, 532, 277);
            c.center(320, 153, &question, 23, TEXT, 492);
            let note = if self.purge_requested {
                "删除后无法恢复，请确认已备份，再长按删除"
            } else if restore {
                "还原到原目录，遇到同名文件会跳过"
            } else {
                "可以在回收站还原，仍会占用存储空间"
            };
            c.center(320, 200, note, 17, DIM, 476);
            if self.marked.len() == 1 {
                if let Some(item) = self.marked.first().and_then(|id| self.items.get(*id)) {
                    c.center(320, 239, item.filename(), 17, AMBER, 486);
                }
            }
            c.button(90, 271, 216, 68, "取消", false);
            c.button(334, 271, 216, 68, target, true);
        } else if let (Some(index), Some(item)) = (self.detail, self.current()) {
            self.draw_detail(c, index, item);
        } else {
            self.draw_grid(c);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::sync::atomic::{AtomicUsize, Ordering};
    use Event::*;

    struct Album(PathBuf);
    impl Album {
        fn new() -> Self {
            static SERIAL: AtomicUsize = AtomicUsize::new(0);
            let n = SERIAL.fetch_add(1, Ordering::Relaxed);
            let path =
                std::env::temp_dir().join(format!("pd-gallery-{}-{}", std::process::id(), n));
            fs::create_dir(&path).unwrap();
            Self(path.canonicalize().unwrap())
        }
        fn fixture(&self, path: &str) -> PathBuf {
            let file = self.0.join(path);
            fs::create_dir_all(file.parent().unwrap()).unwrap();
            fs::write(&file, b"synthetic media placeholder").unwrap();
            file
        }
        fn open(&self) -> Gallery {
            let mut gallery = Gallery::with_roots([self.0.join("picture"), self.0.join("video")]);
            settle(&mut gallery);
            gallery
        }
    }
    impl Drop for Album {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }
    fn settle(g: &mut Gallery) {
        for i in 0..200 {
            if g.scan.is_none() && g.moving.is_none() {
                return;
            }
            g.event(&Tick(i * 30));
        }
        panic!("unexpectedly slow scan");
    }
    fn fire(g: &mut Gallery, key: &str, value: &str) -> Action {
        g.event(&Data(key.to_owned(), value.to_owned()))
    }
    fn request(key: &str, value: &str) -> Action {
        Action::Request(key.to_owned(), value.to_owned())
    }
    fn render(g: &Gallery) {
        let mut c = Canvas::new();
        c.clear();
        g.draw(&mut c);
        assert_eq!(c.pixels.len(), 640 * 480 * 3);
    }

    #[test]
    fn receipt_requires_the_exact_visible_photo() {
        let root = Album::new();
        let p = root.fixture("picture/2026-01-01/000001_000002.jpg");
        let roots = [root.0.join("picture"), root.0.join("video")];
        let wanted = stamp(&p.metadata().unwrap()).unwrap();
        assert!(indexed(&roots, &p, wanted));
        assert!(!indexed(
            &roots,
            &p,
            Stamp {
                len: wanted.len + 1,
                ..wanted
            }
        ));
        for path in [
            "picture/.thumbnail/other.jpg",
            "picture/.pineadesk-trash/other.jpg",
            "video/other.jpg",
        ] {
            let other = root.fixture(path);
            assert!(!indexed(
                &roots,
                &other,
                stamp(&other.metadata().unwrap()).unwrap()
            ));
        }
        fs::remove_file(&p).unwrap();
        assert!(!indexed(&roots, &p, wanted));
    }

    #[test]
    fn single_capture_never_scans_or_allows_library_operations() {
        let root = Album::new();
        let other = root.fixture("picture/other.jpg");
        let mut g = Gallery::with_roots([root.0.join("picture"), root.0.join("video")]);
        assert_eq!(fire(&mut g, "single_capture", "1"), Action::Redraw);
        for i in 0..20 {
            assert_eq!(g.event(&Tick(i * 30)), Action::None);
        }
        assert!(g.scan.is_none() && g.items.is_empty() && g.visible.is_empty());
        assert_eq!(g.event(&Tap(531, 32)), Action::Redraw);
        assert!(g.zoom);
        assert_eq!(g.event(&Tap(301, 221)), Action::Redraw);
        assert!(!g.controls);
        assert_eq!(g.event(&Hold(401, 302)), Action::None);
        assert_eq!(g.event(&Swipe(323, 257, -132, 0)), Action::None);
        assert_eq!(fire(&mut g, "single_capture", "../other.jpg"), Action::None);
        render(&g);
        assert_eq!(g.event(&Back), Action::Home);
        assert!(other.exists() && !g.selecting && g.moving.is_none());
        let mut all = root.open();
        assert_eq!(fire(&mut all, "single_capture", "1"), Action::None);
        assert!(!all.single_capture);
    }

    #[test]
    fn isolated_rust_session_play_mute_seek_and_return() {
        use crate::{pd_close, pd_event, pd_frame, pd_start, PdSession};
        struct Session(*mut PdSession);
        impl Drop for Session {
            fn drop(&mut self) {
                unsafe { pd_close(self.0) }
            }
        }
        impl Session {
            fn send(&mut self, op: i32, x: i32, y: i32, data: &str) -> String {
                let mut output = std::ptr::null();
                let n = unsafe {
                    pd_event(
                        self.0,
                        op,
                        x,
                        y,
                        0,
                        0,
                        100,
                        data.as_ptr(),
                        data.len(),
                        &mut output,
                    )
                };
                assert!(n >= 0);
                if n == 0 {
                    return String::new();
                }
                let reply = unsafe { std::slice::from_raw_parts(output, n as usize) };
                std::str::from_utf8(reply).unwrap().to_owned()
            }
            fn render(&mut self) {
                let rgb = unsafe { pd_frame(self.0, None) };
                assert!(!rgb.is_null());
            }
        }
        let root = Album::new();
        let movie = root.fixture("video/20260724/fake.mp4");
        let mut session = Session(unsafe { pd_start(b"photos".as_ptr(), 6) });
        assert!(!session.0.is_null());
        // pd_start builds only a queue. Replace it before any tick, draw or file access.
        unsafe {
            (*session.0).page = Gallery::with_roots([root.0.join("picture"), root.0.join("video")]);
        }
        for _ in 0..100 {
            if session.send(0, 0, 0, "") == "redraw" {
                break;
            }
        }
        session.render();
        assert_eq!(session.send(1, 98, 174, ""), "redraw");
        assert_eq!(
            session.send(1, 320, 215, ""),
            format!("request\nvideo_play\n{}", movie.display())
        );
        assert_eq!(session.send(5, 0, 0, "video_audio\nready"), "redraw");
        assert_eq!(session.send(5, 0, 0, "video_state\nplaying"), "redraw");
        session.render();
        assert_eq!(session.send(1, 370, 49, ""), "request\nvideo_mute\n1");
        assert_eq!(session.send(5, 0, 0, "video_audio\nmuted"), "redraw");
        assert_eq!(session.send(1, 320, 372, ""), "request\nvideo_seek\n500");
        assert_eq!(session.send(1, 380, 422, ""), "redraw");
        session.render();
        assert_eq!(session.send(1, 344, 44, ""), "request\nvideo_mute\n0");
        assert_eq!(session.send(5, 0, 0, "video_audio\nunavailable"), "redraw");
        session.render();
        assert_eq!(session.send(4, 0, 0, ""), "redraw");
        assert_eq!(session.send(4, 0, 0, ""), "request\nvideo_stop\n");
        assert_eq!(session.send(1, 555, 40, ""), "redraw");
        assert_eq!(session.send(4, 0, 0, ""), "home");
    }

    #[test]
    fn no_media_creates_nothing() {
        let root = Album::new();
        let mut g = root.open();
        assert_eq!(g.visible.len(), 0);
        render(&g);
        assert_eq!(g.event(&Tap(500, 48)), Action::Redraw);
        assert!(g.oldest);
        assert_eq!(g.event(&Back), Action::Home);
        assert_eq!(fs::read_dir(&root.0).unwrap().count(), 0);
    }
    #[test]
    fn groups_by_capture_date_and_selects_each_kind() {
        assert_eq!(folder_day("2024-02-29"), Some(20240229));
        assert_eq!(folder_day("2023-02-29"), None);
        assert_eq!(folder_day("20260228"), Some(20260228));
        assert_eq!(fallback_day(UNIX_EPOCH), 19700101);
        assert_eq!(
            fallback_day(UNIX_EPOCH + Duration::from_secs(1709164800)),
            20240229
        );
        let root = Album::new();
        root.fixture("picture/20260220/a.JPG");
        root.fixture("picture/2026-02-19/sub/b.pNg");
        root.fixture("video/2026_02_20/film.MP4");
        root.fixture("video/2026_02_20/wrong.png");
        root.fixture("picture/2026_02_20/wrong.mp4");
        let mut g = root.open();
        assert_eq!(g.visible.len(), 3);
        assert_eq!(g.pages.len(), 2);
        assert_eq!(g.pages[0].day, 20260220);
        assert_eq!(g.pages[0].end, 2);
        assert_eq!(g.pages[1].day, 20260219);
        g.event(&Tap(142, 99));
        assert_eq!(g.visible.len(), 2);
        g.event(&Tap(257, 99));
        assert_eq!(g.visible.len(), 1);
        g.event(&Tap(400, 99));
        assert!(g.visible.is_empty());
        g.event(&Back);
        assert_eq!(g.visible.len(), 3);
    }
    #[test]
    fn skips_links_hidden_and_excessive_stills() {
        let root = Album::new();
        let source = root.fixture("picture/picture.jpg");
        fs::hard_link(source, root.0.join("picture/copy.jpg")).unwrap();
        root.fixture("picture/.thumbnails/ignore.jpg");
        root.fixture("picture/.secret.jpg");
        root.fixture("picture/one/two/three/deeper/ignore.jpg");
        let huge = root.fixture("picture/large.png");
        fs::File::options()
            .write(true)
            .open(huge)
            .unwrap()
            .set_len(PHOTO_LIMIT + 1)
            .unwrap();
        let regular = root.fixture("picture/one/two/three/photo.jpeg");
        #[cfg(unix)]
        {
            use std::os::unix::fs::symlink;
            symlink(&regular, root.0.join("picture/alias.jpeg")).unwrap();
            symlink(regular.parent().unwrap(), root.0.join("picture/album")).unwrap();
        }
        let g = root.open();
        assert_eq!(g.visible.len(), 1);
        assert_eq!(g.items[0].path, regular);
    }
    #[test]
    fn grid_has_gaps_and_returns_to_right_page() {
        let root = Album::new();
        for i in 0..8 {
            root.fixture(&format!("picture/20260213/img{i}.jpg"));
        }
        let mut g = root.open();
        render(&g);
        assert_eq!(g.event(&Tap(216, 171)), Action::None);
        assert_eq!(g.event(&Tap(31, 264)), Action::None);
        assert_eq!(g.event(&Swipe(3, 233, 139, 1)), Action::None);
        g.event(&Tap(481, 321));
        assert_eq!(g.detail, Some(5));
        render(&g);
        g.event(&Swipe(341, 250, -170, 4));
        assert_eq!(g.detail, Some(6));
        g.event(&Tap(592, 200));
        assert_eq!(g.detail, Some(7));
        g.event(&Tap(320, 240));
        assert!(g.full && !g.controls);
        render(&g);
        g.event(&Tap(320, 240));
        g.event(&Tap(191, 45));
        assert!(!g.full);
        assert_eq!(g.detail, Some(7));
        g.event(&Back);
        assert_eq!(g.page, 1);
        g.event(&Tap(540, 189));
        assert_eq!(g.detail, None);
        g.event(&Tap(72, 419));
        assert_eq!(g.page, 0);
    }
    #[test]
    fn dated_camera_names_sort_fullscreen_and_undo() {
        let root = Album::new();
        let photo = root.fixture("picture/2026-06-11/231120_000042.jpg");
        let movie = root.fixture("video/2026-06-10/092130_073293.mp4");
        let mut g = root.open();
        assert_eq!(g.pages.len(), 2);
        g.event(&Tap(505, 39));
        assert_eq!(g.items[g.visible[0]].path, movie);
        g.event(&Tap(505, 39));
        g.event(&Tap(100, 202));
        assert_eq!(g.current().unwrap().path, photo);
        assert!(g.full && g.controls && !g.zoom);
        g.event(&Tap(328, 40));
        assert!(g.zoom);
        g.event(&Tap(300, 222));
        assert!(!g.controls);
        g.event(&Tap(475, 40));
        assert!(g.controls && !g.confirm);
        g.event(&Tap(475, 40));
        g.event(&Tap(400, 308));
        settle(&mut g);
        assert!(!photo.exists() && movie.exists());
        assert_eq!(g.undo.len(), 1);
        render(&g);
        g.event(&Tap(365, 48));
        settle(&mut g);
        assert!(photo.exists() && movie.exists() && g.undo.is_empty());
    }
    #[test]
    fn purge_only_selected_trash_after_explicit_hold() {
        let root = Album::new();
        let untouched = root.fixture("picture/2026-01-01/120000_000132.jpg");
        let before = root.fixture("picture/2026-01-01/.pineadesk-trash/a.jpg");
        let changed = root.fixture("picture/2026-01-01/.pineadesk-trash/b.jpg");
        let outside = root.fixture("picture/2026-01-01/.pineadesk-trash/notes.txt");
        let mut g = root.open();
        assert!(g.items[g.visible[0]].purge().is_err());
        g.event(&Tap(368, 111));
        g.event(&Hold(67, 201));
        g.event(&Tap(80, 100));
        assert_eq!(g.marked.len(), 2);
        g.event(&Tap(355, 48));
        assert!(g.purge_requested && g.confirm);
        render(&g);
        g.event(&Tap(442, 300));
        assert!(g.moving.is_none());
        g.event(&Back);
        assert!(before.exists() && changed.exists() && !g.purge_requested);
        g.event(&Tap(338, 48));
        fs::write(&changed, b"new external file").unwrap();
        g.event(&Hold(442, 300));
        settle(&mut g);
        assert!(!before.exists() && changed.exists() && untouched.exists() && outside.exists());
        assert_eq!(fs::read(changed).unwrap(), b"new external file");
    }
    #[test]
    fn single_move_needs_confirmation_and_never_overwrites() {
        let root = Album::new();
        let path = root.fixture("picture/20231001/a.jpg");
        let mut g = root.open();
        g.event(&Tap(84, 220));
        g.event(&Tap(513, 41));
        assert!(g.confirm);
        render(&g);
        g.event(&Tap(205, 300));
        assert!(!g.confirm);
        assert!(path.is_file());
        g.event(&Tap(513, 41));
        g.event(&Tap(458, 310));
        assert!(g.moving.is_some());
        render(&g);
        settle(&mut g);
        let saved = path.parent().unwrap().join(TRASH).join("a.jpg");
        assert!(!path.exists());
        assert!(saved.is_file());
        g.event(&Tap(370, 104));
        g.event(&Tap(76, 171));
        fs::write(&path, b"replacement").unwrap();
        g.event(&Tap(440, 300));
        settle(&mut g);
        assert_eq!(fs::read(&path).unwrap(), b"replacement");
        assert_eq!(fs::read(&saved).unwrap(), b"synthetic media placeholder");
    }
    #[test]
    fn bulk_round_trip_and_changed_file_guard() {
        let root = Album::new();
        let first = root.fixture("picture/20260401/a.jpg");
        let second = root.fixture("video/20260401/b.mp4");
        let other = root.fixture("picture/20260401/c.jpeg");
        let mut g = root.open();
        g.event(&Hold(33, 233));
        g.event(&Tap(94, 105)); // select page
        assert_eq!(g.marked.len(), 3);
        g.event(&Tap(550, 42));
        fs::write(&other, b"changed").unwrap();
        g.event(&Tap(450, 287));
        settle(&mut g);
        assert!(!first.exists() && !second.exists() && other.exists());
        g.event(&Tap(356, 112));
        assert_eq!(g.visible.len(), 2);
        g.event(&Tap(479, 113));
        g.event(&Tap(77, 103));
        g.event(&Tap(496, 44));
        g.event(&Tap(408, 287));
        settle(&mut g);
        assert!(first.exists() && second.exists());
        assert_eq!(fs::read(&other).unwrap(), b"changed");
    }
    #[test]
    fn playback_pause_seek_resume_stop() {
        let root = Album::new();
        let movie = root.fixture("video/20250201/sample.mp4");
        let mut g = root.open();
        g.event(&Tap(27, 227));
        render(&g);
        assert_eq!(g.event(&Tap(310, 366)), Action::None);
        assert_eq!(
            g.event(&Tap(322, 230)),
            request("video_play", movie.to_str().unwrap())
        );
        fire(&mut g, "video_state", "playing");
        assert_eq!(g.event(&Tap(240, 431)), request("video_pause", ""));
        fire(&mut g, "video_state", "paused");
        assert_eq!(
            g.event(&Swipe(99, 369, 221, 8)),
            request("video_seek", "500")
        );
        fire(&mut g, "video_pos", "615");
        assert_eq!(g.pos, 615);
        assert_eq!(g.event(&Tap(245, 181)), request("video_resume", ""));
        fire(&mut g, "video_state", "playing");
        g.event(&Tap(409, 421));
        assert!(g.full);
        assert_eq!(g.event(&Tap(600, 425)), request("video_seek", "1000"));
        fire(&mut g, "video_state", "ended");
        render(&g);
        assert!(g.player == Player::Ended);
        assert_eq!(g.event(&Back), Action::Redraw);
        assert_eq!(g.event(&Back), request("video_stop", ""));
        assert_eq!(fire(&mut g, "video_state", "error"), Action::None);
    }
    #[test]
    fn decoder_retries_have_a_limit_and_cancel_on_back() {
        let root = Album::new();
        let movie = root.fixture("video/20250111/bad.mp4");
        let mut g = root.open();
        g.event(&Tap(102, 177));
        g.event(&Tap(240, 224));
        for step in 1..=3 {
            fire(&mut g, "video_state", "error");
            assert_eq!(
                g.event(&Tick(1000 * step)),
                request("video_play", movie.to_str().unwrap())
            );
        }
        fire(&mut g, "video_state", "error");
        assert!(g.player == Player::Failed);
        assert_eq!(g.event(&Tick(10000)), Action::None);
        g.event(&Tap(240, 224));
        fire(&mut g, "video_state", "error");
        assert_eq!(g.event(&Back), request("video_stop", ""));
        assert_eq!(g.event(&Tick(11000)), Action::None);
    }
}
