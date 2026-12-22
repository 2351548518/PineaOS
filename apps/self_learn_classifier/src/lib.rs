//! Local MobileNet self-learning. Clicking an operation first freezes the
//! displayed crop. A separate tap is required to mutate or save anything.
use pinea_sdk::*;

#[derive(Clone, Copy, PartialEq)]
enum Job {
    Class,
    Sample,
    Train,
    Clear,
    Undo,
}
impl Job {
    fn id(self) -> &'static str {
        match self {
            Self::Class => "class",
            Self::Sample => "sample",
            Self::Train => "train",
            Self::Clear => "clear",
            Self::Undo => "undo",
        }
    }
    fn title(self) -> &'static str {
        match self {
            Self::Class => "新增类别",
            Self::Sample => "添加样本",
            Self::Train => "开始学习",
            Self::Clear => "清空分类",
            Self::Undo => "撤回清空",
        }
    }
    fn lines(self) -> [&'static str; 3] {
        match self {
            Self::Class => ["使用框内目标", "创建新的类别。", "仅保存本地特征。"],
            Self::Sample => ["使用框内目标", "增加训练样本。", "仅保存本地特征。"],
            Self::Train => ["使用已有样本", "训练并保存分类器。", "原版数据保持不变。"],
            Self::Clear => [
                "保留上次清空快照。",
                "新建类别前可撤回。",
                "原版数据保持不变。",
            ],
            Self::Undo => [
                "恢复上次清空前的",
                "类别、样本和模型。",
                "原版数据保持不变。",
            ],
        }
    }
}

#[derive(Clone, Copy, PartialEq)]
enum Page {
    Live,
    Confirm(Job),
    Working(Job),
}

#[derive(Default)]
struct Stats {
    classes: u32,
    samples: u32,
    train: u32,
    legacy: bool,
    undo: bool,
    ms: u32,
    similarity: Option<f32>,
    label: String,
}

impl Stats {
    fn parse(frame: &str) -> Option<Self> {
        let mut lines = frame.lines();
        let mut head = lines.next()?.split_ascii_whitespace();
        if head.next()? != "640" || head.next()? != "480" {
            return None;
        }
        let ms = head.next()?.parse().ok()?;
        let mut data = lines.next()?.split_ascii_whitespace();
        let classes = data.next()?.parse().ok()?;
        let samples = data.next()?.parse().ok()?;
        let train = data.next()?.parse().ok()?;
        let legacy = data.next()? == "legacy";
        let undo = data.next()? == "1";
        let similarity = data.next()?.parse::<f32>().ok().filter(|v| v.is_finite());
        let label = lines
            .next()
            .unwrap_or("")
            .chars()
            .filter(|c| !c.is_control())
            .take(64)
            .collect();
        Some(Self {
            classes,
            samples,
            train,
            legacy,
            undo,
            ms,
            similarity,
            label,
        })
    }
}

struct Classifier {
    page: Page,
    started: bool,
    ready: bool,
    failed: bool,
    paused: bool,
    data: Stats,
    now: u64,
    until: u64,
    message: &'static str,
}
impl Classifier {
    fn new() -> Self {
        Self {
            page: Page::Live,
            started: false,
            ready: false,
            failed: false,
            paused: false,
            data: Stats::default(),
            now: 0,
            until: 0,
            message: "",
        }
    }
    fn start(&mut self) -> Action {
        self.started = true;
        self.failed = false;
        self.ready = false;
        self.paused = false;
        self.page = Page::Live;
        Action::Request("model".into(), "mobilenet_v2_no_top".into())
    }
    fn notice(&mut self, message: &'static str) -> Action {
        self.message = message;
        self.until = self.now.saturating_add(2800);
        Action::Redraw
    }
    fn choose(&mut self, job: Job) -> Action {
        if self.data.classes == 0 && job != Job::Class && job != Job::Undo {
            return self.notice("请先新增类别");
        }
        self.page = Page::Confirm(job);
        Action::Request("learn_prepare".into(), job.id().into())
    }
    fn cancel(&mut self) -> Action {
        self.page = Page::Live;
        Action::Request("learn_cancel".into(), String::new())
    }
    fn feedback(&mut self, value: &str) -> Action {
        if value == "prepared" || value == "cancelled" {
            return Action::Redraw;
        }
        self.page = Page::Live;
        self.notice(match value {
            "class" => "已保存新类别",
            "sample" => "已添加样本",
            "train" => "学习完成",
            "cleared" => "已清空，可撤回",
            "restored" => "已恢复上次分类",
            "unchanged" => "模型已学习，无新增样本",
            "empty" => "请先新增类别",
            "denied" => "无法执行，请重新选择",
            _ => "操作失败，已重新载入分类器",
        })
    }
    fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Tick(ms) => {
                self.now = *ms;
                if !self.started {
                    return self.start();
                }
                if let Page::Working(job) = self.page {
                    // A full frame with the busy text can be presented first.
                    self.page = Page::Live;
                    self.paused = false;
                    return Action::Request("learn_commit".into(), job.id().into());
                }
                if !self.message.is_empty() && self.now >= self.until {
                    self.message = "";
                    return Action::Redraw;
                }
            }
            Event::Data(k, v) if k == "vision" => {
                self.failed = v == "error";
                if self.failed {
                    self.ready = false;
                    self.page = Page::Live;
                    self.paused = false;
                }
                return Action::Redraw;
            }
            Event::Data(k, v) if k == "learning" => return self.feedback(v),
            Event::Data(k, v)
                if k == "frame" && self.page == Page::Live && !self.paused && !self.failed =>
            {
                if let Some(data) = Stats::parse(v) {
                    self.data = data;
                    self.ready = true;
                    return Action::Redraw;
                }
            }
            Event::Back | Event::Tap(0..=83, 0..=79) => {
                return if self.page == Page::Live {
                    Action::Home
                } else {
                    self.cancel()
                };
            }
            Event::Tap(x, y) => {
                if let Page::Confirm(job) = self.page {
                    if (394..=459).contains(y) {
                        if (18..=190).contains(x) {
                            return self.cancel();
                        }
                        if (216..=415).contains(x) {
                            self.page = Page::Working(job);
                            return Action::Redraw;
                        }
                    }
                    return Action::None;
                }
                if self.page != Page::Live {
                    return Action::None;
                }
                if (442..=630).contains(x) && (10..=80).contains(y) {
                    if self.failed {
                        return self.start();
                    }
                    if self.ready {
                        self.paused = !self.paused;
                        return Action::Request(
                            "freeze".into(),
                            if self.paused { "1" } else { "0" }.into(),
                        );
                    }
                }
                if self.ready && (438..=622).contains(x) {
                    return match y {
                        98..=162 => self.choose(Job::Class),
                        176..=240 => self.choose(Job::Sample),
                        254..=318 => self.choose(Job::Train),
                        332..=396 => self.choose(if self.data.undo {
                            Job::Undo
                        } else {
                            Job::Clear
                        }),
                        _ => Action::None,
                    };
                }
            }
            _ => {}
        }
        Action::None
    }
    fn preview(&self, c: &mut Canvas, top: i32, h: i32) {
        let left = 218 - h * 2 / 3;
        let x = 218 - h / 2;
        c.media(left, top, h * 4 / 3, h, "@camera", false);
        for (a, b, d, e) in [
            (x, top, x + h, top),
            (x, top + h, x + h, top + h),
            (x, top, x, top + h),
            (x + h, top, x + h, top + h),
        ] {
            c.line(a, b, d, e, 2, MINT);
        }
    }
    fn draw(&self, c: &mut Canvas) {
        if let Page::Confirm(job) | Page::Working(job) = self.page {
            c.header(job.title(), "");
            self.preview(c, 98, 273);
            c.card(418, 98, 205, 273);
            c.center(520, 139, "确认本次操作", 19, MINT, 194);
            for (i, text) in job.lines().iter().enumerate() {
                c.center(520, 195 + i as i32 * 53, text, 16, TEXT, 194);
            }
            if self.page == Page::Working(job) {
                c.center(316, 427, "正在处理，请稍候", 19, MINT, 420);
            } else {
                c.button(18, 394, 172, 65, "取消", false);
                c.button(
                    216,
                    394,
                    199,
                    65,
                    if job == Job::Clear {
                        "确认清空"
                    } else {
                        "确认并保存"
                    },
                    true,
                );
            }
            return;
        }
        c.header(
            "自学习分类",
            if self.failed {
                "重试"
            } else if self.paused {
                "继续"
            } else {
                "暂停"
            },
        );
        if !self.ready {
            c.card(18, 95, 604, 335);
            c.center(
                320,
                213,
                if self.failed {
                    "分类器或镜头不可用"
                } else {
                    "正在加载本地分类器"
                },
                23,
                TEXT,
                550,
            );
            c.center(320, 265, "MobileNet V2", 19, DIM, 550);
            return;
        }
        self.preview(c, 97, 300);
        let s = &self.data;
        if let Some(score) = s.similarity {
            c.rect(73, 101, 291, 41, 10, BG);
            c.text(83, 122, &s.label, 17, TEXT, 152);
            c.text(241, 122, &format!("相似度 {:.2}", score), 15, MINT, 116);
        }
        for (i, job) in [
            Job::Class,
            Job::Sample,
            Job::Train,
            if s.undo { Job::Undo } else { Job::Clear },
        ]
        .iter()
        .enumerate()
        {
            c.button(
                438,
                98 + 78 * i as i32,
                184,
                64,
                job.title(),
                *job == Job::Train || *job == Job::Undo,
            );
        }
        c.circle(27, 431, 5, if self.paused { AMBER } else { MINT });
        c.text(
            45,
            431,
            &format!(
                "类别 {}    样本 {}    本次学习 {}",
                s.classes, s.samples, s.train
            ),
            17,
            TEXT,
            329,
        );
        let status = if self.now < self.until {
            self.message.into()
        } else if self.paused {
            "画面暂停".into()
        } else if s.legacy {
            "只读导入原版数据".into()
        } else {
            format!("本机   {} ms", s.ms)
        };
        c.center(493, 431, &status, 16, MINT, 266);
    }
}

pinea_sdk::application!(Classifier, "self_learn_classifier", Classifier::new());

#[cfg(test)]
mod tests {
    use super::*;
    fn start(data: &str) -> Classifier {
        let mut c = Classifier::new();
        assert_eq!(
            c.event(&Event::Tick(0)),
            Action::Request("model".into(), "mobilenet_v2_no_top".into())
        );
        c.event(&Event::Data("frame".into(), format!("640 480 24\n{data}")));
        c
    }
    #[test]
    fn all_mutations_need_a_second_distinct_tap() {
        for (y, id) in [
            (130, "class"),
            (204, "sample"),
            (275, "train"),
            (350, "clear"),
        ] {
            let mut c = start("2 4 0 legacy 0 0.97\nClass 1");
            assert_eq!(
                c.event(&Event::Tap(510, y)),
                Action::Request("learn_prepare".into(), id.into())
            );
            assert_eq!(c.event(&Event::Tap(510, y)), Action::None);
            assert_eq!(c.event(&Event::Tick(100)), Action::None);
            assert_eq!(c.event(&Event::Tap(280, 420)), Action::Redraw);
            assert_eq!(
                c.event(&Event::Tick(200)),
                Action::Request("learn_commit".into(), id.into())
            );
            assert_eq!(c.event(&Event::Tick(300)), Action::None);
        }
    }
    #[test]
    fn no_training_when_empty_and_back_cancels() {
        let mut c = start("0 0 0 blank 1 -");
        assert_eq!(c.event(&Event::Tap(510, 275)), Action::Redraw);
        assert_eq!(
            c.event(&Event::Tap(510, 350)),
            Action::Request("learn_prepare".into(), "undo".into())
        );
        assert_eq!(
            c.event(&Event::Back),
            Action::Request("learn_cancel".into(), String::new())
        );
        assert_eq!(c.event(&Event::Tick(100)), Action::None);
        assert_eq!(c.event(&Event::Back), Action::Home);
    }
    #[test]
    fn pause_keeps_last_statistics() {
        let mut c = start("1 2 3 legacy 0 0.8\nClass 1");
        assert_eq!(
            c.event(&Event::Tap(520, 44)),
            Action::Request("freeze".into(), "1".into())
        );
        assert_eq!(
            c.event(&Event::Data(
                "frame".into(),
                "640 480 12\n0 0 0 blank 0 -".into()
            )),
            Action::None
        );
        assert_eq!(c.data.samples, 2);
        assert_eq!(
            c.event(&Event::Tap(520, 44)),
            Action::Request("freeze".into(), "0".into())
        );
    }
}
