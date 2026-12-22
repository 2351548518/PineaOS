use super::{Button, Canvas, Phase, Voice};

const TEXT: &str = "#132F3D";
const CARD: &str = "#FFFFFF";
const BG: &str = "#F0F5F7";
const MUTE: &str = "#536F7D";
const DARK: &str = "#113C44";
const TEAL: &str = "#087E70";
const TINT: &str = "#D4F3EA";
const RED: &str = "#AD3746";
const ROWS: usize = 6;

pub(super) fn wrap(text: &str, width: usize) -> Vec<String> {
    // The review screen never elides a suffix or hides a second command.
    let mut out = vec![];
    let mut row = String::new();
    let mut n = 0;
    for ch in text.chars() {
        if n >= width || ch == '\n' {
            out.push(std::mem::take(&mut row));
            n = 0;
            if ch == '\n' {
                continue;
            }
        }
        row.push(ch);
        n += 1;
    }
    if !row.is_empty() {
        out.push(row);
    }
    out
}

#[derive(Copy, Clone)]
struct Key(Button, i32, i32, &'static str, &'static str, &'static str);

impl Voice {
    fn title(&self) -> &'static str {
        match self.mode.as_str() {
            "video" => "视频对话",
            "casual" => "轻松闲聊",
            "start-bg" | "background" => "后台语音",
            _ if self.mode.starts_with("play:") => "语音回放",
            _ => "语音对话",
        }
    }

    fn controls(&self) -> Vec<Key> {
        use Button::*;
        match self.phase {
            Phase::Live => vec![
                Key(
                    Mute,
                    18,
                    181,
                    if self.muted { "恢复收音" } else { "静音" },
                    if self.muted { TEAL } else { CARD },
                    if self.muted { CARD } else { TEAL },
                ),
                Key(Interrupt, 211, 195, "打断回复", TINT, TEAL),
                Key(End, 418, 204, "结束通话", RED, CARD),
            ],
            Phase::Consent => vec![
                Key(Back, 18, 198, "取消", CARD, TEXT),
                Key(
                    Start,
                    228,
                    394,
                    if self.mode == "video" {
                        "开麦和镜头并开始"
                    } else {
                        "开麦并回桌面"
                    },
                    TEAL,
                    CARD,
                ),
            ],
            Phase::Review => {
                let mut keys = vec![Key(Back, 18, 160, "取消", CARD, TEXT)];
                if self.page != 0 {
                    keys.push(Key(Previous, 190, 154, "上一页", CARD, TEAL));
                }
                if (self.page + 1) * ROWS < self.review.len() {
                    keys.push(Key(Next, 356, 266, "继续核对", TEAL, CARD));
                } else {
                    keys.push(Key(Approve, 356, 266, "确认执行", TEAL, CARD));
                }
                keys
            }
            Phase::Background => vec![
                Key(Back, 18, 245, "返回", CARD, TEAL),
                Key(StopBg, 275, 347, "结束后台语音", RED, CARD),
            ],
            Phase::Playback => vec![Key(End, 18, 604, "停止播放", RED, CARD)],
            Phase::Connecting => vec![Key(Back, 18, 604, "取消", CARD, TEAL)],
            Phase::Error => vec![Key(Back, 18, 604, "返回", TEAL, CARD)],
            _ => vec![],
        }
    }

    pub(super) fn hit(&self, x: i32, y: i32) -> Option<Button> {
        if (5..68).contains(&x) && (4..68).contains(&y) && self.phase != Phase::Waiting {
            return Some(Button::Back);
        }
        if !(394..464).contains(&y) {
            return None;
        }
        self.controls()
            .into_iter()
            .find_map(|Key(key, left, w, ..)| (left..left + w).contains(&x).then_some(key))
    }

    fn mast(&self, c: &mut Canvas) {
        c.rect(0, 0, 640, 72, 0, CARD);
        c.rect(0, 71, 640, 1, 0, "#DBE7E9");
        if self.phase != Phase::Waiting {
            c.line(42, 25, 31, 36, 3, TEXT);
            c.line(31, 36, 42, 47, 3, TEXT);
        }
        c.text(72, 36, self.title(), 24, TEXT, 218);
        let model = match self.mode.as_str() {
            "casual" => "MiniCPM-o 4.5",
            _ if self.mode.starts_with("play:") => "VoxCPM2",
            _ => "MiniCPM-o 5",
        };
        c.text(288, 36, model, 18, MUTE, 170);
        let badge = if self.demo {
            "预览".into()
        } else {
            match self.phase {
                Phase::Live | Phase::Playback | Phase::Background => {
                    let prefix = if self.phase == Phase::Background {
                        "剩余 "
                    } else {
                        ""
                    };
                    format!(
                        "{}{:02}:{:02}",
                        prefix,
                        self.elapsed / 60,
                        self.elapsed % 60
                    )
                }
                Phase::Review => {
                    format!("{} / {}", self.page + 1, self.review.len().div_ceil(ROWS))
                }
                Phase::Consent => "仅本次".into(),
                _ => return,
            }
        };
        c.rect(477, 14, 145, 44, 20, TINT);
        c.center(550, 36, &badge, 19, TEAL, 140);
    }

    fn call(&self, c: &mut Canvas) {
        let active = self.meter >= 0 && !self.muted;
        let name = if self.demo {
            "未开麦"
        } else if self.muted {
            "麦克风已静音"
        } else if !active {
            "等待音频"
        } else if self.meter >= 4 {
            "检测到声音"
        } else {
            "麦克风已开启"
        };
        let sub = if self.demo {
            "仅预览，不连接云端"
        } else if self.mode == "video" {
            "镜头开启  ·  每秒发送 1 帧"
        } else if self.mode == "casual" {
            "镜头关闭  ·  闲聊模式"
        } else {
            "镜头关闭  ·  支持任务执行"
        };
        c.rect(18, 86, 604, 134, 20, DARK);
        c.text(40, 123, &self.status, 25, CARD, 315);
        c.text(40, 178, sub, 17, "#BCEBDD", 316);
        c.text(388, 123, name, 19, "#CEFAE9", 207);
        for n in 0..10 {
            let h = 12 + n * 3;
            let ink = if active && self.meter > n {
                "#65E7CA"
            } else {
                "#396166"
            };
            c.rect(388 + 21 * n, 194 - h, 14, h, 5, ink);
        }
        c.rect(18, 234, 604, 144, 20, CARD);
        c.text(38, 258, "回复字幕", 17, TEAL, 128);
        c.text(185, 258, &self.agent, 17, MUTE, 410);
        if self.caption.is_empty() {
            c.text(38, 315, "可以直接说话，回复会显示在这里。", 20, MUTE, 560);
        } else {
            let lines = wrap(&self.caption, 26);
            for (n, row) in lines.iter().skip(lines.len().saturating_sub(3)).enumerate() {
                c.text(38, 292 + n as i32 * 31, row, 20, TEXT, 562);
            }
        }
    }

    pub fn draw(&self, c: &mut Canvas) {
        c.rect(0, 0, 640, 480, 0, BG);
        self.mast(c);
        if self.phase == Phase::Live {
            self.call(c);
        } else {
            c.rect(18, 88, 604, 288, 22, CARD);
            if self.phase == Phase::Review {
                c.text(40, 120, &self.status, 23, TEXT, 555);
                for (i, line) in self
                    .review
                    .iter()
                    .skip(self.page * ROWS)
                    .take(ROWS)
                    .enumerate()
                {
                    c.text(40, 159 + i as i32 * 30, line, 20, TEXT, 558);
                }
                c.text(
                    40,
                    349,
                    "通话已结束。确认后提交任务，可能消耗积分。",
                    17,
                    MUTE,
                    558,
                );
            } else {
                let (title, details): (&str, &[&str]) = match self.phase {
                    Phase::Consent if self.mode == "video" => (
                        "开启全双工视频对话",
                        &[
                            "开启麦克风和摄像头，播放语音回复。",
                            "向 MAP 发送声音、近期上下文和每秒一帧画面。",
                            "按个人 Key 计费，最长 30 分钟。",
                            "离开通话即关闭麦克风和摄像头。",
                        ],
                    ),
                    Phase::Consent => (
                        "开启后台语音",
                        &[
                            "回到桌面后继续收音和播放，最长 3 分钟。",
                            "声音和近期上下文发送至 MAP，按个人 Key 计费。",
                            "摄像头保持关闭，其他录音播放应用可能无法使用。",
                            "可在后台任务中随时结束通话。",
                        ],
                    ),
                    Phase::Background => (
                        "后台语音正在运行",
                        &[
                            "声音发送至 MAP，摄像头关闭。",
                            "返回后仍会继续收音和播放。",
                            "需要使用其他音频应用时，请先结束后台语音。",
                        ],
                    ),
                    Phase::Playback => ("正在播放语音", &["仅本机回放，麦克风和摄像头关闭。"]),
                    Phase::Connecting => ("正在准备音频", &["准备好后会显示通话状态。"]),
                    Phase::Waiting => ("正在处理", &["请稍候。"]),
                    Phase::Error => ("操作未完成", &[]),
                    _ => ("已结束", &[]),
                };
                c.text(
                    42,
                    137,
                    title,
                    25,
                    if self.phase == Phase::Error {
                        RED
                    } else {
                        TEAL
                    },
                    550,
                );
                if self.phase == Phase::Error {
                    for (i, row) in wrap(&self.status, 24).iter().take(4).enumerate() {
                        c.text(42, 199 + i as i32 * 37, row, 20, TEXT, 550);
                    }
                } else {
                    for (i, row) in details.iter().enumerate() {
                        c.text(42, 197 + i as i32 * 43, row, 19, TEXT, 553);
                    }
                }
            }
        }
        for Key(_, x, width, label, fill, ink) in self.controls() {
            c.rect(x, 394, width, 70, 17, fill);
            c.center(x + width / 2, 429, label, 21, ink, width - 10);
        }
    }
}
