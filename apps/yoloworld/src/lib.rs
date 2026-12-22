//! Local YOLO-World. Voice has a dedicated opt-in, then an independent
//! confirmation before creating a local text feature. Never start it on Tick.
use pinea_sdk::*;
use pinea_sdk::vision::{Mode, Profile, Vision};

#[derive(PartialEq)]
enum Page {
    Camera,
    Guide,
    Loading,
    Recording,
    Transcribing,
    Confirm,
    Learning,
    Error,
}

struct World {
    view: Vision,
    page: Page,
    paused: bool,
    ready: bool,
    active: String,
    candidate: String,
    message: &'static str,
}

impl World {
    fn new() -> Self {
        // Vision's rectangular overlay path draws our detector's XYWH results.
        // SDK model requests are translated to the local single-class driver.
        let view = Vision::new(Profile {
            mode: Mode::Pose,
            title: "目标检测",
            model: "YOLO-World",
            thresholds: [0.5, 0.45, 0.0],
            describe: None,
        });
        Self {
            view,
            page: Page::Camera,
            paused: false,
            ready: false,
            active: "person".into(),
            candidate: String::new(),
            message: "",
        }
    }

    fn resume(&mut self) -> Action {
        self.page = Page::Camera;
        self.candidate.clear();
        Action::Request("world_cancel".into(), String::new())
    }

    fn transition(&mut self, key: &str, value: &str) -> Action {
        match key {
            "world_stage" if value == "cancelled" => return Action::Redraw,
            "world_stage" if self.page == Page::Loading && value == "record" => {
                self.page = Page::Recording
            }
            "world_stage" if self.page == Page::Recording && value == "transcribe" => {
                self.page = Page::Transcribing
            }
            "world_label" if self.page == Page::Transcribing => {
                if value.is_empty()
                    || value.len() > 48
                    || !value
                        .bytes()
                        .all(|b| b.is_ascii_lowercase() || b == b' ' || b == b'-')
                {
                    self.message = "请清楚说出一个英文物品名";
                    self.page = Page::Error;
                } else {
                    self.candidate = value.into();
                    self.page = Page::Confirm;
                }
            }
            "world_active" if self.page == Page::Learning && self.candidate == value => {
                self.active = std::mem::take(&mut self.candidate);
                self.page = Page::Camera;
            }
            "world_error" if self.page != Page::Camera => {
                self.page = Page::Error;
                self.message = match value {
                    "label" => "未识别到英文物品名",
                    "timeout" => "本地处理超时",
                    "memory" => "本地语音学习需要 4 GB 版本",
                    "asr" => "语音模型或麦克风不可用",
                    "learn" => "生成特征失败，已保留原目标",
                    _ => "本地操作未完成",
                };
            }
            _ => return Action::None,
        }
        Action::Redraw
    }

    fn event(&mut self, e: &Event) -> Action {
        if let Event::Data(k, v) = e {
            if k.starts_with("world_") {
                return self.transition(k, v);
            }
            if k == "vision" {
                if v == "error" {
                    self.page = Page::Camera;
                    self.ready = false;
                    self.paused = false;
                } else if v == "preview" {
                    self.active.clear();
                }
                return self.view.event(e);
            }
        }
        if self.page != Page::Camera {
            return match e {
                Event::Back | Event::Tap(0..=83, 0..=79) | Event::Tap(18..=230, 372..=455) => {
                    self.resume()
                }
                Event::Tap(384..=622, 372..=455) if self.page == Page::Guide => {
                    self.page = Page::Loading;
                    Action::Request("world_listen".into(), "3".into())
                }
                Event::Tap(384..=622, 372..=455) if self.page == Page::Confirm => {
                    self.page = Page::Learning;
                    Action::Request("world_learn".into(), self.candidate.clone())
                }
                Event::Tap(384..=622, 372..=455) if self.page == Page::Error => {
                    self.page = Page::Guide;
                    Action::Redraw
                }
                _ => Action::None,
            };
        }
        match e {
            Event::Data(k, _) if k == "frame" => self.ready = true,
            Event::Tap(240..=425, 16..=80) if self.ready && !self.paused => {
                self.page = Page::Guide;
                self.candidate.clear();
                return Action::Request("freeze".into(), "1".into());
            }
            _ => {}
        }
        match self.view.event(e) {
            Action::Request(k, _) if k == "model" => {
                self.active = "person".into();
                Action::Request(k, "world person".into())
            }
            Action::Request(k, v) if k == "freeze" => {
                self.paused = v == "1";
                Action::Request(k, v)
            }
            other => other,
        }
    }

    fn draw(&self, c: &mut Canvas) {
        if self.page == Page::Camera {
            self.view.draw(c);
            if self.ready {
                if !self.paused {
                    c.button(240, 19, 185, 57, "学习目标", false);
                }
                c.rect(40, 427, 320, 38, 8, BG);
                let target = if self.active.is_empty() {
                    "缺少模板，请学习目标".to_owned()
                } else {
                    format!("检测  ·  {}", self.active)
                };
                c.text(49, 446, &target, 16, DIM, 300);
            }
            return;
        }
        c.header("学习目标", "");
        c.card(20, 97, 600, 245);
        let (title, detail, tip, button) = match self.page {
            Page::Guide => (
                "录制 3 秒英文物品名",
                "模型就绪后自动开始，请等候录音提示。",
                "例如 car 或 water bottle，声音仅在本机处理。",
                "启动录音",
            ),
            Page::Loading => (
                "正在准备本地语音模型",
                "请等待录音提示。",
                "可以随时取消。",
                "",
            ),
            Page::Recording => (
                "正在录音 · 3 秒",
                "请说出一个英文物品名。",
                "例如 car 或 water bottle。",
                "",
            ),
            Page::Transcribing => (
                "正在本地转写",
                "录音已结束。",
                "请稍候，确认后才会创建新模板。",
                "",
            ),
            Page::Confirm => (
                &self.candidate[..],
                "将英文名称和特征保存到本机并开始检测。",
                "不保存录音或画面。",
                "确认并学习",
            ),
            Page::Learning => (
                "正在生成本地特征",
                &self.candidate[..],
                "成功后自动切换检测目标。",
                "",
            ),
            Page::Error => (
                self.message,
                "可返回继续检测，或重新学习。",
                "只支持英文类别。",
                "再试一次",
            ),
            Page::Camera => return,
        };
        c.center(
            320,
            156,
            title,
            24,
            if self.page == Page::Recording {
                AMBER
            } else {
                MINT
            },
            548,
        );
        c.center(320, 222, detail, 19, TEXT, 552);
        c.center(320, 275, tip, 17, DIM, 552);
        c.button(18, 372, 212, 83, "取消", false);
        if !button.is_empty() {
            c.button(384, 372, 238, 83, button, true);
        }
    }
}
pinea_sdk::application!(World, "yoloworld", World::new());

#[cfg(test)]
mod tests {
    use super::*;
    fn camera() -> World {
        let mut w = World::new();
        assert_eq!(
            w.event(&Event::Tick(1)),
            Action::Request("model".into(), "world person".into())
        );
        w.event(&Event::Data("frame".into(), "320 320 33".into()));
        w
    }
    #[test]
    fn camera_path_never_requests_voice_or_disk() {
        let mut w = camera();
        assert_eq!(w.event(&Event::Tick(30000)), Action::None);
        assert_eq!(
            w.event(&Event::Tap(520, 44)),
            Action::Request("freeze".into(), "1".into())
        );
        assert_eq!(
            w.event(&Event::Tap(520, 44)),
            Action::Request("freeze".into(), "0".into())
        );
        assert_eq!(w.event(&Event::Back), Action::Home);
    }
    #[test]
    fn voice_and_generation_require_separate_explicit_taps() {
        let mut w = camera();
        assert_eq!(
            w.event(&Event::Tap(315, 47)),
            Action::Request("freeze".into(), "1".into())
        );
        assert_eq!(
            w.event(&Event::Tap(500, 402)),
            Action::Request("world_listen".into(), "3".into())
        );
        assert_eq!(w.event(&Event::Tap(500, 402)), Action::None);
        w.transition("world_stage", "record");
        w.transition("world_stage", "transcribe");
        w.transition("world_label", "water bottle");
        assert!(w.page == Page::Confirm);
        assert_eq!(
            w.event(&Event::Tap(501, 406)),
            Action::Request("world_learn".into(), "water bottle".into())
        );
        w.transition("world_active", "water bottle");
        assert!(w.page == Page::Camera);
        assert_eq!(w.active, "water bottle");
    }
    #[test]
    fn cancellation_discards_late_labels() {
        let mut w = camera();
        w.event(&Event::Tap(312, 49));
        w.event(&Event::Tap(510, 411));
        assert_eq!(
            w.event(&Event::Back),
            Action::Request("world_cancel".into(), String::new())
        );
        assert_eq!(w.transition("world_label", "car"), Action::None);
        assert_eq!(w.active, "person");
        assert_eq!(w.event(&Event::Back), Action::Home);
    }
}
