//! PineaBench v2. No workload is launched until the second tap.
//! Keep both load controls inside the desktop's protected benchmark region.
use crate::{Action, Canvas, Event, AMBER, DIM, MINT, TEXT};

struct Mode {
    id: &'static str,
    name: &'static str,
    title: &'static str,
    detail: &'static str,
    workload: &'static str,
    warning: &'static str,
}

const MODES: [Mode; 5] = [
    Mode {
        id: "cv",
        name: "CV",
        title: "图像处理",
        detail: "Maix Image 和 OpenCV · 使用内置样图",
        workload: "二值化、色块、直方图、二维码、轮廓",
        warning: "会占用 CPU 和部分 NPU，使用本地样图。",
    },
    Mode {
        id: "display",
        name: "显示",
        title: "显示提交",
        detail: "从 320 × 240 到 1080p · 每项 12 帧",
        workload: "统计桌面托管通道提交画面的时间",
        warning: "屏幕将切换测试图。结果受桌面限帧影响。",
    },
    Mode {
        id: "npu",
        name: "NPU",
        title: "模型推理",
        detail: "YOLO 检测与前向计算 · 使用内置样图",
        workload: "测试已安装模型的单缓冲和双缓冲调用时间",
        warning: "会密集调用 NPU，请先结束其他推理任务。",
    },
    Mode {
        id: "stress",
        name: "稳态",
        title: "NPU 稳态",
        detail: "8 组定频推理 · 每秒最多 10 次",
        workload: "YOLO11n 平均检测延迟和各组最高 CPU 温度",
        warning: "持续负载会发热，请保持散热。",
    },
    Mode {
        id: "cpu",
        name: "CPU",
        title: "单线程运算",
        detail: "固定 256 KiB 数据 · 每项 12 次均值",
        workload: "缓冲区 CRC32、Deflate 压缩和解压缩",
        warning: "短时占用单个 CPU 核心。",
    },
];

const ROWS: usize = 5;

#[derive(Clone, Copy, PartialEq)]
enum Screen {
    Select,
    Warning,
    Running,
    Stopping,
    Result,
    History,
}

pub struct Benchmark {
    mode: usize,
    screen: Screen,
    now: u64,
    start: u64,
    seconds: u64,
    stage: String,
    meta: String,
    rows: Vec<(String, String)>,
    page: usize,
    error: Option<&'static str>,
    history: Vec<(String, String)>,
    record: String,
    from_history: bool,
    storage: String,
}

impl Benchmark {
    pub fn new() -> Self {
        Self {
            mode: 0,
            screen: Screen::Select,
            now: 0,
            start: 0,
            seconds: 0,
            stage: String::new(),
            meta: String::new(),
            rows: Vec::new(),
            page: 0,
            error: None,
            history: Vec::new(),
            record: String::new(),
            from_history: false,
            storage: String::new(),
        }
    }

    fn pages(&self) -> usize {
        let n = if self.screen == Screen::History {
            self.history.len()
        } else {
            self.rows.len()
        };
        1 + n.saturating_sub(1) / ROWS
    }

    fn turn(&mut self, next: bool) -> Action {
        let n = match self.screen {
            Screen::Select => MODES.len(),
            Screen::Result | Screen::History => self.pages(),
            _ => return Action::None,
        };
        if n == 1 {
            return Action::None;
        }
        let pos = if self.screen == Screen::Select {
            &mut self.mode
        } else {
            &mut self.page
        };
        *pos = (*pos + if next { 1 } else { n - 1 }) % n;
        Action::Redraw
    }

    fn back(&mut self) -> Action {
        match self.screen {
            Screen::Select => Action::Home,
            Screen::Running => {
                self.screen = Screen::Stopping;
                Action::Request("benchmark_stop".into(), String::new())
            }
            Screen::Stopping => Action::None,
            Screen::Result if self.from_history => {
                self.page = self
                    .history
                    .iter()
                    .position(|item| item.0 == self.record)
                    .unwrap_or(0)
                    / ROWS;
                self.screen = Screen::History;
                self.storage.clear();
                Action::Redraw
            }
            _ => {
                self.screen = Screen::Select;
                Action::Redraw
            }
        }
    }

    fn tap(&mut self, x: i32, y: i32) -> Action {
        if (12..=80).contains(&x) && (16..=80).contains(&y) {
            return self.back();
        }
        let top = (448..624).contains(&x) && (16..=80).contains(&y);
        let foot = (400..460).contains(&y);
        match self.screen {
            Screen::Select => {
                if top {
                    self.screen = Screen::History;
                    self.history.clear();
                    self.page = 0;
                    self.storage.clear();
                    return Action::Request("benchmark_history".into(), String::new());
                }
                if (98..153).contains(&y) && (20..620).contains(&x) && (x - 20) % 122 < 112 {
                    self.mode = ((x - 20) / 122) as usize;
                    return Action::Redraw;
                }
                if foot && (20..220).contains(&x) {
                    return self.turn(true);
                }
                if foot && (420..620).contains(&x) {
                    self.screen = Screen::Warning;
                    return Action::Redraw;
                }
            }
            Screen::Warning => {
                if (344..396).contains(&y) {
                    if (20..220).contains(&x) {
                        return self.back();
                    }
                    // No overlap with the selector's Start button. Accidental
                    // double taps, repeated holds and stale events cannot run it.
                    if (420..620).contains(&x) {
                        self.screen = Screen::Running;
                        self.from_history = false;
                        self.record.clear();
                        self.storage.clear();
                        self.start = self.now;
                        self.seconds = 0;
                        self.page = 0;
                        self.rows.clear();
                        self.meta.clear();
                        self.stage = "正在准备测试".into();
                        self.error = None;
                        return Action::Request("benchmark_run".into(), MODES[self.mode].id.into());
                    }
                }
            }
            Screen::Running if top || (foot && (420..620).contains(&x)) => return self.back(),
            Screen::History => {
                if (20..620).contains(&x) && (134..379).contains(&y) {
                    let index = self.page * ROWS + ((y - 134) / 49) as usize;
                    if let Some(item) = self.history.get(index) {
                        return Action::Request("benchmark_record".into(), item.0.clone());
                    }
                }
                if foot && (20..220).contains(&x) {
                    return self.turn(false);
                }
                if foot && (420..620).contains(&x) {
                    return self.turn(true);
                }
            }
            Screen::Result => {
                if top {
                    if self.record.is_empty() {
                        return self.back();
                    }
                    return Action::Request("benchmark_export".into(), self.record.clone());
                }
                if foot && (20..220).contains(&x) {
                    return self.turn(false);
                }
                if foot && (420..620).contains(&x) {
                    return self.turn(true);
                }
            }
            _ => {}
        }
        Action::None
    }

    fn data(&mut self, key: &str, value: &str) -> Action {
        if key == "bench_history_error" && matches!(self.screen, Screen::History | Screen::Result) {
            self.storage = "无法读取记录或导出文件".into();
            return Action::Redraw;
        }
        if self.screen == Screen::Result && key == "bench_export" {
            self.storage = format!("已导出  {}", value.chars().take(70).collect::<String>());
            return Action::Redraw;
        }
        if self.screen == Screen::History {
            if key == "bench_history" {
                self.history.clear();
                for line in value.lines().take(16) {
                    let parts: Vec<_> = line.split('\t').collect();
                    if let [id, kind, date, n, ms] = parts[..] {
                        let Some(mode) = MODES.iter().find(|m| m.id == kind) else {
                            continue;
                        };
                        let text = format!(
                            "{}     {}     {} 项    {:.1} s",
                            date,
                            mode.name,
                            n,
                            ms.parse::<u64>().unwrap_or(0) as f64 / 1000.0
                        );
                        self.history.push((id.into(), text));
                    }
                }
                return Action::Redraw;
            }
            if key == "bench_record" {
                let mut lines = value.lines();
                let fields: Vec<_> = lines.next().unwrap_or("").splitn(4, '\t').collect();
                if let [id, mode, ms, meta] = fields[..] {
                    let Some(i) = MODES.iter().position(|m| m.id == mode) else {
                        return Action::None;
                    };
                    self.record = id.into();
                    self.mode = i;
                    self.seconds = ms.parse::<u64>().unwrap_or(0) / 1000;
                    self.meta = meta.into();
                    self.rows = lines
                        .take(128)
                        .filter_map(|s| s.split_once('\t'))
                        .map(|(a, b)| (a.into(), b.into()))
                        .collect();
                    self.page = 0;
                    self.error = None;
                    self.storage.clear();
                    self.screen = Screen::Result;
                    self.from_history = true;
                    return Action::Redraw;
                }
            }
            return Action::None;
        }
        if !matches!(self.screen, Screen::Running | Screen::Stopping) {
            return Action::None;
        }
        match key {
            "bench_stopped" => self.screen = Screen::Select,
            "bench_stopping" => self.screen = Screen::Stopping,
            "bench_error" => {
                self.screen = Screen::Result;
                self.error = Some(match value {
                    "timeout" => "测试超时，已请求终止",
                    "surface" => "当前显示通道不支持此测试",
                    "assets" => "未找到测试样图、模型或 SDK",
                    "hot" => "处理器温度达到 70 °C，待降温后重试",
                    "sensor" => "无法读取 CPU 温度，已停止测试",
                    "busy" => "上一次测试仍在退出",
                    "thermal" => "处理器温度达到 75 °C，已停止测试",
                    _ => "测试中断，请检查模型、样图和可用内存",
                });
            }
            _ if self.screen != Screen::Running => return Action::None,
            "bench_started" => {}
            "bench_meta" => self.meta = value.chars().take(40).collect(),
            "bench_stage" => self.stage = value.chars().take(40).collect(),
            "bench_row" => {
                let Some((name, result)) = value.split_once('\t') else {
                    return Action::None;
                };
                if self.rows.len() >= 128 || name.is_empty() || result.is_empty() {
                    return Action::None;
                }
                self.rows.push((
                    name.chars().take(54).collect(),
                    result.chars().take(35).collect(),
                ));
            }
            "bench_done" => {
                self.screen = Screen::Result;
                if self.rows.is_empty() {
                    self.error = Some("没有取得有效测试数据");
                } else if value == "unsaved" {
                    self.storage = "记录未能写入，仅本次可见".into();
                } else {
                    self.record = value.into();
                }
            }
            _ => return Action::None,
        }
        Action::Redraw
    }

    pub fn event(&mut self, e: &Event) -> Action {
        match *e {
            Event::Tap(x, y) => self.tap(x, y),
            Event::Back => self.back(),
            Event::Swipe(_, _, dx, dy)
                if dx.unsigned_abs() >= 80 && dx.unsigned_abs() > dy.unsigned_abs() =>
            {
                self.turn(dx < 0)
            }
            Event::Tick(t) => {
                self.now = t;
                let seconds = t.saturating_sub(self.start) / 1000;
                if self.screen == Screen::Running && seconds != self.seconds {
                    self.seconds = seconds;
                    Action::Redraw
                } else {
                    Action::None
                }
            }
            Event::Data(ref k, ref v) => self.data(k, v),
            _ => Action::None,
        }
    }

    pub fn draw(&self, c: &mut Canvas) {
        let m = &MODES[self.mode];
        match self.screen {
            Screen::Select => {
                c.header("性能测试", "测试历史");
                for (i, item) in MODES.iter().enumerate() {
                    c.button(20 + i as i32 * 122, 98, 112, 55, item.name, self.mode == i);
                }
                c.card(20, 173, 600, 205);
                c.text(46, 213, m.title, 28, TEXT, 548);
                c.text(46, 257, m.detail, 20, MINT, 548);
                c.text(46, 293, m.workload, 18, TEXT, 548);
                c.line(46, 320, 590, 320, 1, "#416471");
                c.text(
                    46,
                    348,
                    "PineaBench v2  ·  请仅比较同版本结果",
                    17,
                    DIM,
                    548,
                );
                c.button(20, 400, 200, 60, "切换模式", false);
                c.center(
                    320,
                    430,
                    &format!("{} / {}", self.mode + 1, MODES.len()),
                    18,
                    DIM,
                    150,
                );
                c.button(420, 400, 200, 60, "开始测试", true);
            }
            Screen::Warning => {
                c.header(m.title, "");
                c.card(20, 101, 600, 220);
                c.text(46, 140, "确认运行测试", 25, AMBER, 548);
                c.text(46, 193, m.warning, 20, TEXT, 548);
                c.text(
                    46,
                    235,
                    "可点返回停止，CPU 达到 75 °C 自动停止。",
                    19,
                    TEXT,
                    548,
                );
                c.text(46, 278, "最近 16 份完成记录保存在本机。", 17, DIM, 548);
                c.button(20, 344, 200, 52, "取消", false);
                c.button(420, 344, 200, 52, "确认运行", true);
            }
            Screen::Running | Screen::Stopping => {
                let stopping = self.screen == Screen::Stopping;
                c.header(m.title, if stopping { "" } else { "停止" });
                c.card(20, 100, 600, 278);
                c.text(
                    46,
                    140,
                    if stopping {
                        "正在停止"
                    } else {
                        &self.stage
                    },
                    23,
                    MINT,
                    548,
                );
                c.text(
                    46,
                    186,
                    &format!("已用 {} 秒   ·   {} 条结果", self.seconds, self.rows.len()),
                    20,
                    TEXT,
                    548,
                );
                c.text(46, 228, &self.meta, 18, DIM, 548);
                c.line(46, 257, 590, 257, 1, "#416471");
                if let Some((name, value)) = self.rows.last() {
                    c.text(46, 291, name, 18, TEXT, 548);
                    c.text(46, 334, value, 23, MINT, 548);
                } else {
                    c.text(46, 307, "正在等待首组数据", 19, DIM, 548);
                }
                if !stopping {
                    c.button(420, 400, 200, 60, "停止测试", false);
                }
            }
            Screen::History => {
                c.header("测试历史", "");
                c.card(20, 92, 600, 292);
                c.text(
                    38,
                    114,
                    if self.storage.is_empty() {
                        "最近 16 份结果  ·  点按查看详情"
                    } else {
                        &self.storage
                    },
                    17,
                    DIM,
                    560,
                );
                if self.history.is_empty() {
                    c.center(320, 240, "暂无测试记录", 20, TEXT, 540);
                }
                for (i, (_, line)) in self
                    .history
                    .iter()
                    .skip(self.page * ROWS)
                    .take(ROWS)
                    .enumerate()
                {
                    c.button(32, 134 + i as i32 * 49, 576, 44, line, false);
                }
                if self.pages() > 1 {
                    c.button(20, 400, 200, 60, "上一页", false);
                    c.button(420, 400, 200, 60, "下一页", false);
                }
                c.center(
                    320,
                    430,
                    &format!("{} / {}", self.page + 1, self.pages()),
                    18,
                    DIM,
                    140,
                );
            }
            Screen::Result => {
                c.header(
                    &format!(
                        "{} · {}",
                        m.title,
                        if self.error.is_none() {
                            "结果"
                        } else {
                            "未完成"
                        }
                    ),
                    if self.record.is_empty() {
                        "返回选择"
                    } else {
                        "导出 CSV"
                    },
                );
                c.card(20, 92, 600, 291);
                if !self.storage.is_empty() {
                    c.text(38, 119, &self.storage, 15, MINT, 560);
                } else if let Some(message) = self.error {
                    c.text(38, 119, message, 18, AMBER, 560);
                } else {
                    c.text(
                        38,
                        119,
                        &format!(
                            "{} 项   {} 秒   {}",
                            self.rows.len(),
                            self.seconds,
                            self.meta
                        ),
                        17,
                        DIM,
                        560,
                    );
                }
                for (i, (label, value)) in self
                    .rows
                    .iter()
                    .skip(self.page * ROWS)
                    .take(ROWS)
                    .enumerate()
                {
                    let y = 165 + i as i32 * 47;
                    c.text(38, y, label, 16, TEXT, 344);
                    c.text(389, y, value, 16, MINT, 215);
                }
                if self.pages() > 1 {
                    c.button(20, 400, 200, 60, "上一页", false);
                    c.button(420, 400, 200, 60, "下一页", false);
                }
                c.center(
                    320,
                    430,
                    &format!("{} / {}", self.page + 1, self.pages()),
                    18,
                    DIM,
                    140,
                );
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    fn tap(b: &mut Benchmark, x: i32, y: i32) -> Action {
        b.event(&Event::Tap(x, y))
    }
    fn data(b: &mut Benchmark, k: &str, v: &str) -> Action {
        b.event(&Event::Data(k.into(), v.into()))
    }
    fn start(b: &mut Benchmark, mode: &str) {
        assert!(matches!(tap(b, 550, 433), Action::Redraw));
        assert!(matches!(tap(b, 550, 433), Action::None));
        assert!(matches!(b.event(&Event::Hold(550, 367)), Action::None));
        assert!(matches!(tap(b,550,367), Action::Request(k,v) if k=="benchmark_run" && v==mode));
        assert!(matches!(tap(b, 550, 367), Action::None));
    }

    #[test]
    fn every_workload_needs_a_separate_confirm_tap() {
        for (i, m) in MODES.iter().enumerate() {
            let mut b = Benchmark::new();
            tap(&mut b, 50 + i as i32 * 122, 113);
            start(&mut b, m.id);
            assert!(matches!(b.event(&Event::Back),Action::Request(k,_) if k=="benchmark_stop"));
            assert!(matches!(b.event(&Event::Back), Action::None));
            data(&mut b, "bench_stopped", "");
            assert!(matches!(b.event(&Event::Back), Action::Home));
        }
    }

    #[test]
    fn presets_and_history_do_not_start_a_test() {
        let mut b = Benchmark::new();
        assert!(matches!(tap(&mut b, 58, 448), Action::Redraw));
        assert_eq!(b.mode, 1);
        b.event(&Event::Swipe(478, 230, -329, 0));
        assert_eq!(b.mode, 2);
        assert!(matches!(tap(&mut b,510,34),Action::Request(k,_) if k=="benchmark_history"));
        data(
            &mut b,
            "bench_history",
            "123\tcpu\t2026-01-02 12:32:44\t3\t1578",
        );
        assert!(
            matches!(tap(&mut b,210,150),Action::Request(k,v) if k=="benchmark_record" && v=="123")
        );
        data(&mut b, "bench_record", "123\tcpu\t1578\tmean\nabc\t123");
        assert_eq!(b.rows.len(), 1);
        assert!(
            matches!(tap(&mut b,500,50),Action::Request(k,v) if k=="benchmark_export" && v=="123")
        );
        b.event(&Event::Back);
        b.event(&Event::Back);
        assert!(matches!(tap(&mut b, 24, 24), Action::Home));
        tap(&mut b, 540, 427);
        b.event(&Event::Back);
        assert!(matches!(tap(&mut b, 550, 360), Action::None));
    }

    #[test]
    fn results_are_paginated_and_stale_events_ignored() {
        let mut b = Benchmark::new();
        start(&mut b, "cv");
        b.event(&Event::Tick(2400));
        for _ in 0..7 {
            data(&mut b, "bench_row", "OpenMV binary\t1 ms, 1000 fps");
        }
        data(&mut b, "bench_done", "");
        data(&mut b, "bench_row", "late\t1");
        assert_eq!(b.rows.len(), 7);
        assert_eq!(b.seconds, 2);
        tap(&mut b, 500, 425);
        assert_eq!(b.page, 1);
        tap(&mut b, 500, 425);
        assert_eq!(b.page, 0);
        b.event(&Event::Back);
        start(&mut b, "cv");
        assert!(b.rows.is_empty());
        data(&mut b, "bench_done", "");
        assert!(b.error.is_some());
    }
}
