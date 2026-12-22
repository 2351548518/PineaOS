//! 640 × 480 touch UI for isolated inference jobs. No credentials or frame bytes in Rust events.
use pinea_sdk::{Action, Canvas, Event, TEXT, DIM, AMBER, MINT, ime, hid_keys};
use std::cell::{RefCell, Cell};
const INK: &str = "#102937";
const BOX: &str = "#1A4050";
const TILE: &str = "#244D5D";
const SOFT: &str = "#80A6B3";
const CORAL: &str = "#FFABB1";
const BLUE: &str = "#93DAFF";
const LILAC: &str = "#D7C5FF";
#[derive(Clone, Copy, Debug, PartialEq)]
pub enum Feature {
    Chat,
    Vision,
    Speech,
    Art,
    Ocr,
    Vista,
    Omni,
    Vox,
}
use Feature::*;
type Choice = (&'static str, &'static str, &'static str);
impl Feature {
    fn info(self) -> (&'static str, &'static str, &'static str) {
        match self {
            Chat => ("随身问答", "想知道什么？", MINT),
            Vision => ("本地视觉", "读懂眼前的画面", BLUE),
            Speech => ("语音识别", "把声音变成文字", MINT),
            Art => ("灵感画室", "从一句话开始", LILAC),
            Ocr => ("文档识别", "拍下纸上的文字", AMBER),
            Vista => ("视觉问答", "带着问题去拍照", BLUE),
            Omni => ("实时对话", "聊一聊吧", MINT),
            Vox => ("语音合成", "让文字有声音", LILAC),
        }
    }
    fn choices(self) -> &'static [Choice] {
        match self {
            Chat => &[
                ("board", "本机助手", "离线查状态、时间或算式"),
                ("qwen", "Qwen 0.5B", "本地模型 · 4 GB 机型"),
                ("cpm", "MiniCPM 5", "2B · 只发送这次输入"),
            ],
            Vision => &[
                ("detect", "物品与位置", "YOLO11 · 本地检测"),
                ("read", "画面文字", "PP-OCR · 本地识别"),
                ("smol", "SmolVLM", "英文描述 · 4 GB 机型"),
                ("intern", "InternVL", "中文或英文 · 4 GB 机型"),
                ("q3", "Qwen3-VL", "中文或英文 · 4 GB 机型"),
                ("small", "MiniCPM-V", "云端问答 · 上传定格图"),
            ],
            Speech => &[
                ("digits", "数字", "连读数字 · 15 秒"),
                ("dictate", "普通话", "需 lmS 词库 · 15 秒"),
                ("kws", "唤醒词", "匹配三句关键词 · 15 秒"),
                ("sense", "SenseVoice", "多语言识别 · 4 GB 机型"),
                ("transcribe", "云端听写", "MiniCPM-o 5 · 5 秒"),
            ],
            Art => &[
                ("scene", "山水画", "本地程序绘画 · 无需模型"),
                ("style", "照片转绘", "本地调色与版画效果"),
                ("txt2img", "文字生图", "LCM-LoRA · 4 GB 机型"),
                ("img2img", "参考图生成", "LCM-LoRA · 4 GB 机型"),
            ],
            Ocr => &[
                ("ocr", "文档解析", "MiniCPM-OCR · 提取版面"),
                ("score", "识别并核验", "OCR + Jev · 单段文字"),
                ("read", "本地文字", "PP-OCR · 不上传"),
            ],
            Vista => &[
                ("small", "轻量问答", "MiniCPM-V 4.7 · 1B"),
                ("large", "深入分析", "MiniCPM-V 4.7 · 35B"),
                ("detect", "本地物品", "YOLO11 · 不上传"),
            ],
            Omni => &[
                ("o5", "工具语音", "MiniCPM-o 5 · 时间与板况"),
                ("video", "视频对话", "MiniCPM-o 5 · 摄像头"),
                ("casual", "轻松聊", "MiniCPM-o 4.5 · 仅声音"),
            ],
            Vox => &[
                ("say", "自然朗读", "VoxCPM2 · 标准音色"),
                ("clone", "我的声音", "VoxCPM2 · 录制自己的声音"),
            ],
        }
    }
    fn prompts(self) -> &'static [&'static str] {
        match self {
            Chat => &[
                "查看内存、存储和运行时间",
                "今天是星期几？",
                "(640 * 480 * 3) / 1024",
            ],
            Vision => &["简单描述这张图片。", "Describe this image briefly."],
            Vista => &[
                "请描述画面中的物品和位置。",
                "识别画面中的文字并翻译成中文。",
                "解释图表里最重要的变化。",
            ],
            Art => &[
                "晚霞映着群山，湖面有风",
                "蓝色月夜，星河与山谷",
                "清晨的森林，薄雾和太阳",
                "snowy mountains above a quiet lake",
            ],
            Vox => &[
                "你好，我是松果。愿你今天有新的发现。",
                "慢慢吸气，停一停，再缓缓呼出。",
                "Good morning. Have a wonderful day.",
            ],
            _ => &[""],
        }
    }
}
fn req(s: &str) -> Action {
    Action::Request("ai".into(), s.into())
}
fn inside(x: i32, y: i32, l: i32, t: i32, w: i32, h: i32) -> bool {
    x >= l && x < l + w && y >= t && y < t + h
}
fn split(s: &str, limit: usize) -> Vec<String> {
    let mut rows = vec![];
    let mut row = String::new();
    let mut n = 0;
    for c in s.chars().take(12000) {
        let units = if c.is_ascii() { 1 } else { 2 };
        if c == '\n' || n + units > limit {
            rows.push(std::mem::take(&mut row));
            n = 0;
            if c == '\n' {
                continue;
            }
        }
        if !c.is_control() {
            row.push(c);
            n += units;
        }
    }
    if !row.is_empty() {
        rows.push(row)
    }
    rows
}
#[derive(Copy, Clone, Debug, PartialEq)]
enum Stage {
    Home,
    Options,
    Keyboard,
    Preview,
    Review,
    Consent,
    Running,
    Result,
}
use Stage::*;

#[derive(Default)]
struct Editor {
    ime: RefCell<ime::Ime>,
    visible: Cell<bool>,
    hint: &'static str,
}
impl Editor {
    fn begin(&mut self, text: &str) {
        self.ime.get_mut().set_text(text.to_owned());
        self.visible.set(false);
        self.hint = "";
    }
    fn draw(&self, c: &mut Canvas) {
        c.header(
            if self.hint.is_empty() {
                "编辑内容"
            } else {
                self.hint
            },
            "清空",
        );
        self.ime.borrow_mut().draw(
            c,
            &ime::Options {
                max_chars: 384,
                max_bytes: 384 * 4,
                multiline: true,
                prompt: "输入完成后返回核对".into(),
                ..Default::default()
            },
        );
        self.visible.set(true);
    }
}

pub struct Studio {
    kind: Feature,
    mode: usize,
    page: Stage,
    previous: Stage,
    ready: bool,
    cloud_voice: bool,
    hearing: bool,
    prompt: String,
    choice: usize,
    edit: Editor,
    source: bool,
    generated: bool,
    sample: bool,
    clip: bool,
    rows: Vec<String>,
    offset: usize,
    note: String,
    current: String,
    muted: bool,
    started: u64,
    now: u64,
    frame: u64,
}
impl Studio {
    pub fn new(kind: Feature) -> Self {
        Self {
            kind,
            mode: 0,
            page: Home,
            previous: Home,
            ready: false,
            cloud_voice: false,
            hearing: false,
            prompt: kind.prompts()[0].to_owned(),
            choice: 0,
            edit: Editor::default(),
            source: false,
            generated: false,
            sample: false,
            clip: false,
            rows: vec![],
            offset: 0,
            note: String::new(),
            current: String::new(),
            muted: false,
            started: 0,
            now: 0,
            frame: 0,
        }
    }
    fn mode(&self) -> Choice {
        self.kind.choices()[self.mode]
    }
    fn cloud(&self) -> bool {
        matches!(
            self.mode().0,
            "small"
                | "large"
                | "cpm"
                | "ocr"
                | "score"
                | "say"
                | "clone"
                | "o5"
                | "video"
                | "casual"
                | "transcribe"
        )
    }
    fn photo(&self) -> bool {
        matches!(self.kind, Vision | Vista | Ocr) || matches!(self.mode().0, "style" | "img2img")
    }
    fn editable(&self) -> bool {
        matches!(self.kind, Art | Vox | Chat)
            || self.kind == Vista && self.mode().0 != "detect"
            || self.kind == Vision && matches!(self.mode().0, "intern" | "q3" | "small")
    }
    fn go(&mut self, p: Stage) -> Action {
        if self.page == Keyboard && p != Keyboard {
            hid_keys::poll(false);
            self.edit.ime.get_mut().clear();
            self.edit.visible.set(false);
        }
        self.page = p;
        Action::Redraw
    }
    fn edited(&mut self, event: ime::Event) -> Action {
        self.edit.hint = "";
        match event {
            ime::Event::Ignored => return Action::None,
            ime::Event::Submit => {
                let text = self.edit.ime.get_mut().text.trim();
                if !text.is_empty() {
                    self.prompt = text.to_owned()
                }
                self.note.clear();
                // Only commit the prompt. Running a job and confirming cloud use
                // remain distinct actions, including for a hardware Enter key.
                return self.go(self.previous);
            }
            ime::Event::Cancel => return self.back(),
            ime::Event::Limit => self.edit.hint = "已达输入上限",
            ime::Event::Pending => self.edit.hint = "请先选择候选字词",
            ime::Event::Changed => (),
        }
        Action::Redraw
    }
    fn begin(&mut self, job: &str) -> Action {
        self.current = job.to_owned();
        self.page = Running;
        self.note.clear();
        self.rows.clear();
        self.offset = 0;
        self.started = self.now;
        self.muted = false;
        req(&format!("run\n{job}\n{}", self.prompt))
    }
    fn reset(&mut self) -> Action {
        self.source = false;
        self.sample = false;
        self.generated = false;
        self.clip = false;
        self.rows.clear();
        self.note.clear();
        self.page = Home;
        req("clear")
    }
    fn act(&mut self) -> Action {
        if self.photo() && !self.source {
            self.note.clear();
            self.page = Preview;
            return req("preview");
        }
        if self.mode().0 == "clone" && !self.sample {
            return self.begin("sample");
        }
        self.hearing = false;
        if self.cloud() {
            self.previous = self.page;
            self.go(Consent)
        } else {
            self.begin(self.mode().0)
        }
    }
    fn stop(&mut self) -> Action {
        self.page = if self.source { Review } else { Home };
        self.note.clear();
        req("cancel")
    }
    fn back(&mut self) -> Action {
        match self.page {
            Home => Action::Home,
            Running | Preview => self.stop(),
            Options | Consent | Keyboard => self.go(self.previous),
            Review => self.reset(),
            Result if self.source => self.go(Review),
            Result => self.go(Home),
        }
    }
    fn show_lines(&mut self, t: &str, tail: bool) {
        self.rows = split(t, 46);
        self.offset = if tail {
            self.rows.len().saturating_sub(6)
        } else {
            0
        };
    }
    fn data(&mut self, key: &str, value: &str) -> Action {
        match key {
            "ready" => {
                self.ready = true;
                let (v, hint) = value.split_once('\n').unwrap_or(("", value));
                self.cloud_voice = v == "cloud";
                self.note = hint.to_owned();
            }
            "preview" => {
                if self.page != Preview {
                    return Action::None;
                }
            }
            "still" => {
                self.source = true;
                self.generated = false;
                self.page = Review;
                self.note.clear();
            }
            "progress" => self.note = value.chars().take(65).collect(),
            "draft" => self.show_lines(value, true),
            "error" => {
                self.page = if self.source { Review } else { Home };
                self.note = value.chars().take(65).collect();
            }
            "text" => {
                self.show_lines(value, false);
                self.page = Result;
                self.note.clear();
            }
            "clip" => {
                self.clip = true;
                self.show_lines(&self.prompt.clone(), false);
                self.page = Result;
                self.note = "音频已生成，可在本机播放".into();
            }
            "sample" => {
                self.sample = true;
                self.note = "已录制本人音色，确认后才会上传".into();
                self.page = Home;
            }
            "dictated" => {
                self.prompt = value.chars().take(384).collect();
                self.page = if self.source { Review } else { Home };
                self.note = "已转写，请核对内容".into();
            }
            "image" => {
                self.source = true;
                self.generated = true;
                self.page = Result;
                self.note = "已生成 · 点保存后写入相册".into();
            }
            "finished" => {
                self.page = if self.kind == Vox { Result } else { Home };
                self.note = "已结束".into();
            }
            "saved" => self.note = "已保存到本机相册".into(),
            _ => return Action::None,
        }
        Action::Redraw
    }
    fn stride(&self) -> i32 {
        if self.kind.choices().len() > 5 {
            61
        } else {
            72
        }
    }
    fn scroll(&mut self, up: bool) -> Action {
        let n = 7;
        self.offset = if up {
            (self.offset + n).min(self.rows.len().saturating_sub(1) / n * n)
        } else {
            self.offset.saturating_sub(n)
        };
        Action::Redraw
    }
    fn tap(&mut self, x: i32, y: i32, held: bool) -> Action {
        let top = inside(x, y, 448, 16, 174, 62);
        if inside(x, y, 14, 15, 66, 66) {
            return self.back();
        }
        if self.page == Running {
            if top {
                return self.stop();
            }
            if self.kind == Omni && y >= 382 && y < 458 {
                if x < 205 {
                    self.muted = !self.muted;
                    return req(if self.muted { "mute" } else { "unmute" });
                }
                if x < 415 {
                    return req("interrupt");
                }
            }
            if inside(x, y, 420, 382, 202, 75) {
                return self.stop();
            }
            return Action::None;
        }
        if self.page == Consent {
            if top || inside(x, y, 22, 380, 207, 77) {
                return self.back();
            }
            if held && inside(x, y, 239, 380, 376, 77) {
                return self.begin(if self.hearing { "heard" } else { self.mode().0 });
            }
            return Action::None;
        }
        if self.page == Options {
            if top {
                return self.back();
            }
            for i in 0..self.kind.choices().len() {
                if inside(
                    x,
                    y,
                    20,
                    90 + self.stride() * i as i32,
                    600,
                    self.stride() - 5,
                ) {
                    if i != self.mode {
                        self.mode = i;
                        self.sample = false;
                        self.clip = false;
                        if self.photo() && self.source {
                            self.page = Review;
                            self.note.clear();
                            return req("mode");
                        }
                        return self.reset();
                    }
                    return self.back();
                }
            }
            return Action::None;
        }
        if self.page == Keyboard {
            if top {
                self.edit.ime.get_mut().clear();
                self.edit.hint = "";
                return Action::Redraw;
            }
            let event = self.edit.ime.get_mut().tap(x, y);
            return self.edited(event);
        }
        if self.page == Preview {
            if top {
                return self.back();
            }
            if inside(x, y, 432, 367, 186, 82) {
                return req("freeze");
            }
            return Action::None;
        }
        if self.page == Result {
            if top {
                return self.reset();
            }
            if self.generated {
                if inside(x, y, 20, 377, 183, 76) {
                    self.mode = if self.mode >= 2 { 3 } else { 1 };
                    return self.go(Review);
                }
                if inside(x, y, 217, 377, 185, 76) {
                    return self.begin(self.mode().0);
                }
                if inside(x, y, 419, 377, 195, 76) {
                    return req("save");
                }
            } else {
                if inside(x, y, 20, 381, 145, 72) {
                    return self.scroll(false);
                }
                if inside(x, y, 177, 381, 143, 72) {
                    return self.scroll(true);
                }
                if inside(x, y, 332, 381, 287, 72) {
                    if self.clip {
                        return self.begin("play");
                    }
                    return self.back();
                }
            }
            return Action::None;
        }
        if top {
            self.previous = self.page;
            return self.go(Options);
        }
        if self.editable() {
            if inside(x, y, 20, 253, 450, 75) {
                self.previous = self.page;
                self.edit.begin(&self.prompt);
                return self.go(Keyboard);
            }
            if inside(x, y, 480, 253, 140, 75) {
                let p = self.kind.prompts();
                self.choice = (self.choice + 1) % p.len();
                self.prompt = p[self.choice].to_owned();
                return Action::Redraw;
            }
        }
        if inside(x, y, 20, 382, 185, 74) {
            if self.source {
                self.source = false;
                self.generated = false;
                self.note.clear();
                self.page = Preview;
                return req("preview");
            }
            if self.sample {
                return self.reset();
            }
            if self.editable() {
                if self.cloud_voice {
                    self.hearing = true;
                    self.previous = self.page;
                    return self.go(Consent);
                }
                return self.begin("voice");
            }
            self.previous = self.page;
            return self.go(Options);
        }
        if inside(x, y, 218, 382, 400, 74) {
            return self.act();
        }
        Action::None
    }
    pub fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Back => self.back(),
            Event::Tap(x, y) => self.tap(*x, *y, false),
            Event::Hold(x, y) => self.tap(*x, *y, true),
            Event::Swipe(_, y, dx, dy)
                if self.page == Keyboard && (80..140).contains(y) && dx.abs() > dy.abs() =>
            {
                self.edit.ime.get_mut().move_by(-dx / 18);
                Action::Redraw
            }
            Event::Swipe(_, _, dx, dy)
                if self.page == Result && !self.generated && dx.abs().max(dy.abs()) > 52 =>
            {
                self.scroll(if dy.abs() > dx.abs() {
                    *dy < 0
                } else {
                    *dx < 0
                })
            }
            Event::Data(k, v) => self.data(k, v),
            Event::Tick(now) => {
                self.now = *now;
                if !self.ready {
                    self.ready = true;
                    return req("status");
                }
                if let Some(k) = hid_keys::poll(self.page == Keyboard && self.edit.visible.get()) {
                    let event = self.edit.ime.get_mut().key(k);
                    return self.edited(event);
                }
                if self.page == Running && self.frame != now / 150 {
                    self.frame = now / 150;
                    return Action::Redraw;
                }
                Action::None
            }
            _ => Action::None,
        }
    }

    fn emblem(&self, c: &mut Canvas, x: i32, y: i32, color: &str) {
        c.circle(x, y, 56, TILE);
        c.circle(x, y, 46, INK);
        match self.kind {
            Ocr | Vista | Vision => {
                for i in [-1, 1] {
                    for j in [-1, 1] {
                        c.line(x + i * 27, y + j * 24, x + i * 13, y + j * 24, 3, color);
                        c.line(x + i * 27, y + j * 24, x + i * 27, y + j * 9, 3, color);
                    }
                }
                if self.kind == Ocr {
                    for i in 0..3 {
                        c.line(
                            x - 13,
                            y - 9 + i * 9,
                            x + 11 - i % 2 * 6,
                            y - 9 + i * 9,
                            3,
                            color,
                        );
                    }
                } else {
                    c.circle(x, y, 15, color);
                    c.circle(x, y, 10, INK);
                    c.circle(x + 4, y - 4, 4, color);
                }
            }
            Chat => {
                c.rect(x - 29, y - 21, 58, 38, 14, color);
                c.line(x - 16, y + 24, x - 8, y + 14, 6, color);
                for i in [-1, 0, 1] {
                    c.circle(x + i * 12, y - 2, 3, INK);
                }
            }
            Art => {
                c.circle(x + 11, y - 15, 8, AMBER);
                for (a, b, d, e) in [
                    (-29, 17, -9, -11),
                    (-9, -11, 13, 17),
                    (6, 8, 16, -3),
                    (16, -3, 29, 17),
                    (-29, 17, 29, 17),
                ] {
                    c.line(x + a, y + b, x + d, y + e, 3, color)
                }
            }
            _ => {
                for (i, b) in [6, 14, 10, 26, 17, 8, 16, 5].iter().enumerate() {
                    c.rect(x - 31 + i as i32 * 8, y - b, 5, b * 2, 2, color)
                }
            }
        }
    }
    fn notice(&self, c: &mut Canvas, alt: &str) {
        c.center(
            320,
            352,
            if self.note.is_empty() {
                alt
            } else {
                &self.note
            },
            17,
            if self.note.is_empty() { DIM } else { AMBER },
            600,
        )
    }
    fn main(&self, c: &mut Canvas) {
        let (title, statement, color) = self.kind.info();
        let (op, name, desc) = self.mode();
        c.header(title, &format!("{}  ›", name));
        c.rect(20, 90, 600, 150, 24, BOX);
        let x = if self.source {
            c.media(32, 102, 168, 126, "@picture", false);
            218
        } else {
            self.emblem(c, 100, 165, color);
            181
        };
        let label = if self.cloud() {
            "MAP · 个人账户"
        } else {
            "仅在本机"
        };
        c.circle(x + 5, 123, 5, color);
        c.text(x + 19, 123, label, 16, color, 305);
        c.text(
            x,
            164,
            if self.source {
                "已定格，等待确认"
            } else {
                statement
            },
            26,
            TEXT,
            382,
        );
        c.text(x, 209, desc, 18, DIM, 382);
        if self.editable() {
            c.rect(20, 256, 451, 67, 18, INK);
            c.text(35, 276, "轻点编辑", 14, SOFT, 200);
            c.text(35, 303, &self.prompt, 18, TEXT, 422);
            c.button(480, 256, 140, 67, "换示例", false);
        } else {
            c.rect(20, 256, 600, 67, 18, INK);
            let hint = match op {
                "video" => "开启后会实时发送声音和镜头画面",
                "o5" => "可询问当前时间、内存和开机时长",
                "casual" => "单独的语音会话，不读取历史消息",
                "kws" => "小爱同学  /  天猫精灵  /  天气怎么样",
                "digits" => "请清晰地连续说出一串数字",
                "transcribe" => "上传 5 秒语音，由 MiniCPM-o 5 转写",
                "dictate" | "sense" => "点开始再说话，录音和转写均在本机",
                "smol" => "本机生成英文描述",
                _ => "点右上角选择模式，拍照后可重新取景",
            };
            c.center(320, 290, hint, 18, DIM, 570);
        }
        self.notice(
            c,
            if self.photo() && !self.source {
                "打开镜头仅在本机预览"
            } else if self.cloud() {
                "发送前需要确认，可能消耗 MAP 积分"
            } else {
                "工作结束后自动释放模型"
            },
        );
        c.button(
            20,
            385,
            185,
            66,
            if self.source {
                "重新取景"
            } else if self.sample {
                "清除录音"
            } else if self.editable() {
                if self.cloud_voice {
                    "云端听写"
                } else {
                    "语音输入"
                }
            } else {
                "切换模式"
            },
            false,
        );
        let action = if self.photo() && !self.source {
            "打开镜头"
        } else if op == "clone" && !self.sample {
            "录制本人声音 · 4 秒"
        } else {
            match self.kind {
                Chat => "回答问题",
                Vision => "分析画面",
                Speech => {
                    if op == "transcribe" {
                        "云端听写"
                    } else {
                        "开始录音"
                    }
                }
                Art => "生成画作",
                Vista => "看图回答",
                Ocr => "识别文字",
                Omni => "开始对话",
                Vox => "合成语音",
            }
        };
        c.rect(218, 385, 402, 66, 23, color);
        c.center(419, 418, action, 21, INK, 373);
    }
    fn lines(&self, c: &mut Canvas, top: i32, n: usize, spacing: i32) {
        for (i, s) in self.rows.iter().skip(self.offset).take(n).enumerate() {
            c.text(41, top + spacing * i as i32, s, 20, TEXT, 555)
        }
    }
    fn consent(&self, c: &mut Canvas) {
        c.header("发送前确认", "取消");
        let (a, b) = match if self.hearing {
            "transcribe"
        } else {
            self.mode().0
        } {
            "transcribe" => (
                "录制并发送接下来 5 秒的声音",
                "MiniCPM-o 5 转写，仅使用本次录音",
            ),
            "o5" => (
                "实时语音、设备状态工具的查询结果",
                "连接期间开麦并播放回答，最长 10 分钟",
            ),
            "video" => (
                "实时语音、每秒一张镜头画面",
                "连接期间开麦、开镜头并播放回答",
            ),
            "casual" => ("实时语音", "连接期间开麦并播放回答，最长 10 分钟"),
            "clone" => (
                "刚录制的声音和要朗读的文字",
                "仅使用本人声音。长按表示本人同意",
            ),
            "score" => ("定格图片与识别出的文字", "文档识别后会再次提交给 Jev 核验"),
            "ocr" => ("定格的文档图片", "请检查画面内是否含有私密信息"),
            "small" | "large" => ("定格图片和当前问题", "请检查画面内是否含有私密信息"),
            _ => ("本次编辑的文字", "不会发送本地聊天记录"),
        };
        c.rect(20, 92, 600, 260, 23, BOX);
        c.text(46, 129, "ModelBest · 个人 API", 17, MINT, 540);
        c.text(46, 179, a, 23, TEXT, 548);
        c.text(46, 228, b, 18, DIM, 552);
        c.line(46, 261, 596, 261, 1, TILE);
        c.text(
            46,
            300,
            "会消耗账户积分，已发出的内容无法撤回",
            18,
            AMBER,
            560,
        );
        c.button(22, 384, 205, 68, "取消", false);
        c.button(240, 384, 375, 68, "长按确认并发送", true);
    }
    pub fn draw(&self, c: &mut Canvas) {
        let (_, _, color) = self.kind.info();
        match self.page {
            Home | Review => self.main(c),
            Keyboard => self.edit.draw(c),
            Consent => self.consent(c),
            Options => {
                c.header("选择模式", "返回");
                for (i, (key, name, desc)) in self.kind.choices().iter().enumerate() {
                    let y = 90 + i as i32 * self.stride();
                    let chosen = self.mode == i;
                    c.rect(
                        20,
                        y,
                        600,
                        self.stride() - 5,
                        18,
                        if chosen { TILE } else { BOX },
                    );
                    c.circle(51, y + 32, 10, if chosen { color } else { SOFT });
                    c.circle(51, y + 32, if chosen { 4 } else { 8 }, INK);
                    c.node("option", 320, y + 32, name, chosen);
                    c.text(75, y + 32, name, 19, TEXT, 154);
                    c.text(232, y + 32, desc, 16, DIM, 336);
                    if matches!(
                        *key,
                        "small"
                            | "large"
                            | "cpm"
                            | "ocr"
                            | "score"
                            | "say"
                            | "clone"
                            | "o5"
                            | "video"
                            | "casual"
                            | "transcribe"
                    ) {
                        c.circle(593, y + 32, 4, AMBER)
                    }
                }
            }
            Preview => {
                c.header("取景", "关闭镜头");
                c.rect(20, 90, 377, 354, 23, INK);
                c.media(29, 129, 360, 270, "@camera", false);
                c.center(518, 151, "本机预览", 21, color, 190);
                c.center(518, 207, "请保持稳定", 17, TEXT, 190);
                c.center(518, 243, "定格后可检查", 17, DIM, 190);
                c.center(518, 281, "此时不上传", 17, DIM, 190);
                c.button(430, 368, 188, 77, "定格", true);
            }
            Running => {
                c.header(
                    if self.kind == Omni {
                        "实时语音"
                    } else {
                        "处理中"
                    },
                    "结束",
                );
                c.rect(20, 89, 600, 267, 23, BOX);
                let seconds = self.now.saturating_sub(self.started) / 1000;
                c.text(
                    42,
                    121,
                    if self.note.is_empty() {
                        "正在准备"
                    } else {
                        &self.note
                    },
                    18,
                    color,
                    435,
                );
                c.center(
                    547,
                    121,
                    &format!("{:02}:{:02}", seconds / 60, seconds % 60),
                    18,
                    DIM,
                    104,
                );
                if self.rows.is_empty() {
                    for i in 0..31 {
                        let h = (0.5 + 0.5 * ((i as f32 * 0.83 + self.frame as f32 * 0.47).sin()))
                            * (1.0 - ((i - 15) as f32).abs() / 18.0);
                        let l = 5 + (49.0 * h) as i32;
                        c.rect(
                            110 + i * 14,
                            227 - l,
                            7,
                            2 * l,
                            3,
                            if self.muted { SOFT } else { color },
                        );
                    }
                    c.center(
                        320,
                        309,
                        if self.muted {
                            "麦克风已静音"
                        } else {
                            "可随时点结束"
                        },
                        17,
                        DIM,
                        520,
                    );
                } else {
                    self.lines(c, 166, 6, 33)
                }
                if self.kind == Omni {
                    c.button(
                        20,
                        385,
                        178,
                        66,
                        if self.muted { "取消静音" } else { "静音" },
                        self.muted,
                    );
                    c.button(210, 385, 198, 66, "打断", false);
                }
                c.rect(420, 385, 200, 66, 22, CORAL);
                c.center(520, 418, "结束", 19, INK, 176)
            }
            Result => {
                c.header("本次结果", "重新开始");
                if self.generated {
                    c.rect(20, 87, 600, 244, 20, INK);
                    c.media(28, 90, 584, 238, "@picture", false);
                    self.notice(c, "");
                    c.button(20, 383, 183, 68, "继续转绘", false);
                    c.button(217, 383, 185, 68, "再生成", false);
                    c.button(419, 383, 195, 68, "保存相册", true);
                } else {
                    c.rect(20, 87, 600, 279, 20, BOX);
                    self.lines(c, 114, 7, 34);
                    c.center(
                        320,
                        341,
                        &format!(
                            "{} / {}",
                            self.offset / 7 + 1,
                            (self.rows.len() + 6).max(7) / 7
                        ),
                        16,
                        DIM,
                        92,
                    );
                    c.button(20, 384, 145, 67, "上一页", false);
                    c.button(177, 384, 143, 67, "下一页", false);
                    c.button(
                        332,
                        384,
                        287,
                        67,
                        if self.clip {
                            "播放语音"
                        } else if self.kind == Speech {
                            "返回首页"
                        } else {
                            "返回编辑"
                        },
                        true,
                    )
                }
            }
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn no_side_effects_on_open() {
        for k in [Chat, Vision, Speech, Art, Ocr, Vista, Omni, Vox] {
            let mut app = Studio::new(k);
            assert_eq!(app.event(&Event::Tick(1)), req("status"));
            assert_eq!(app.event(&Event::Tick(10)), Action::None);
            assert_eq!(app.event(&Event::Back), Action::Home);
            assert!(90 + app.stride() * app.kind.choices().len() as i32 <= 460);
        }
    }
    #[test]
    fn cloud_requires_review_and_hold() {
        let mut s = Studio::new(Vista);
        assert_eq!(s.tap(400, 416, false), req("preview"));
        assert_eq!(s.tap(560, 398, false), req("freeze"));
        s.data("still", "");
        s.tap(400, 416, false);
        assert_eq!(s.page, Consent);
        assert_eq!(s.tap(400, 416, false), Action::None);
        assert!(
            matches!(s.tap(400,416,true),Action::Request(_,value) if value.starts_with("run\nsmall\n"))
        );
        assert_eq!(s.back(), req("cancel"));
        assert_eq!(s.page, Review);
    }
    #[test]
    fn no_transport_marker_and_cloud_dictation_requires_hold() {
        let mut app = Studio::new(Chat);
        app.data("ready", "cloud\n小内存版");
        assert_eq!(app.note, "小内存版");
        assert_eq!(app.tap(120, 417, false), Action::Redraw);
        assert_eq!(app.page, Consent);
        assert_eq!(app.tap(401, 421, false), Action::None);
        assert!(
            matches!(app.tap(401,421,true),Action::Request(_,v) if v.starts_with("run\nheard\n"))
        );
    }
    #[test]
    fn voice_requires_separate_actions() {
        let mut s = Studio::new(Vox);
        s.mode = 1;
        assert!(matches!(s.act(),Action::Request(_,v) if v.starts_with("run\nsample\n")));
        s.data("sample", "");
        s.act();
        assert_eq!(s.page, Consent);
        assert_eq!(s.tap(421, 407, false), Action::None);
        s.back();
        assert_eq!(s.tap(47, 410, false), req("clear"));
        assert!(!s.sample);
    }
    #[test]
    fn keyboard_and_paging() {
        let mut s = Studio::new(Chat);
        let mut c = Canvas::new();
        let old = s.prompt.clone();
        s.tap(48, 280, false);
        assert_eq!(s.page, Keyboard);
        s.tap(520, 38, false);
        s.draw(&mut c);
        for (x, y) in [(398, 361), (398, 294), (282, 431), (540, 431)] {
            assert_eq!(s.tap(x, y, false), Action::Redraw);
            s.draw(&mut c);
        }
        assert_eq!(s.page, Home);
        assert_eq!(s.prompt, "我");
        assert_ne!(s.prompt, old);
        s.tap(48, 280, false);
        s.draw(&mut c);
        s.tap(520, 38, false);
        s.draw(&mut c);
        s.tap(398, 361, false);
        assert!(s.edit.ime.get_mut().pending());
        assert_eq!(s.back(), Action::Redraw);
        assert_eq!(s.prompt, "我");
        assert!(!s.edit.ime.get_mut().pending());
        assert_eq!(split("中文\nAB\n明天", 4), vec!["中文", "AB", "明天"]);
    }
}
