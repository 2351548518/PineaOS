use pinea_sdk::{Action, Canvas, Event, AMBER, BG, CARD, DIM, TEXT, MINT};
const BLUE: &str = "#96D8FE";
const RED: &str = "#FFAA9A";
const SIZES: [&str; 4] = ["640 × 480", "1280 × 720", "1920 × 1080", "2560 × 1440"];
const RATES: [u32; 7] = [1, 2, 4, 8, 16, 32, 64];
fn req(v: &str) -> Action {
    Action::Request("stream".into(), v.into())
}
#[derive(Clone, Copy, PartialEq)]
pub enum Output {
    Rtsp,
    Rtmp,
    Web,
}
#[derive(PartialEq)]
enum Stage {
    Setup,
    Confirm,
    Loading,
    Pair,
    Live,
}
pub struct Publish {
    out: Output,
    stage: Stage,
    mic: bool,
    h265: bool,
    vbr: bool,
    res: usize,
    rate: usize,
    urls: Vec<String>,
    page: usize,
    show: bool,
    target: String,
    note: &'static str,
    now: u64,
    start: u64,
}
impl Publish {
    pub fn new(out: Output) -> Self {
        Self {
            out,
            stage: Stage::Setup,
            mic: false,
            h265: false,
            vbr: false,
            res: if out == Output::Web { 1 } else { 0 },
            rate: if out == Output::Web { 2 } else { 1 },
            urls: vec![],
            page: 0,
            show: false,
            target: String::new(),
            note: "",
            now: 0,
            start: 0,
        }
    }
    fn name(&self) -> &'static str {
        match self.out {
            Output::Rtmp => "RTMP 直播",
            Output::Rtsp => "RTSP 推流",
            Output::Web => "WebRTC 视频",
        }
    }
    fn back(&mut self) -> Action {
        match self.stage {
            Stage::Setup => Action::Home,
            Stage::Confirm => {
                self.stage = Stage::Setup;
                Action::Redraw
            }
            _ => req("stop"),
        }
    }
    fn setup(&mut self) {
        self.stage = Stage::Setup;
        self.mic = false;
        self.urls.clear();
        self.target.clear();
        self.page = 0;
        self.show = false
    }
    fn data(&mut self, value: &str) -> Action {
        let mut parts = value.lines();
        match parts.next().unwrap_or_default() {
            "target" => {
                self.stage = Stage::Setup;
                self.target = parts.next().unwrap_or_default().into();
                self.note = "请核对直播服务器，推流密钥已隐藏";
            }
            "scan" => self.stage = Stage::Pair,
            "loading" => {
                self.stage = Stage::Loading;
                self.start = self.now
            }
            "running" => {
                self.stage = Stage::Live;
                self.start = self.now;
                self.urls = parts.take(8).map(String::from).collect();
            }
            r => {
                self.setup();
                self.note = match r {
                    "invalid" => "二维码格式错误，请使用 rtmp://主机/应用/流名",
                    "off" => "已停止并释放设备",
                    "timeout" => "操作超时，已关闭镜头",
                    _ => "启动或传输失败，请检查镜头、网络和端口",
                }
            }
        }
        Action::Redraw
    }
    fn tap(&mut self, x: i32, y: i32) -> Action {
        if x < 84 && y < 82 {
            return self.back();
        }
        if self.stage == Stage::Confirm {
            if (20..292).contains(&x) && (358..452).contains(&y) {
                return self.back();
            }
            return Action::None;
        }
        if self.stage != Stage::Setup {
            if (20..620).contains(&x) && (388..456).contains(&y) {
                return self.back();
            }
            if self.stage == Stage::Live && self.out != Output::Rtmp {
                if x >= 443 && y < 80 {
                    self.show = !self.show;
                    return Action::Redraw;
                }
                if self.show && self.urls.len() > 1 && (84..380).contains(&y) {
                    self.page = (self.page + 1) % self.urls.len();
                    return Action::Redraw;
                }
            }
            return Action::None;
        }
        if !(20..620).contains(&x) {
            return Action::None;
        }
        self.note = "";
        match y {
            90..=194 if x < 314 => {
                self.res = if self.res == 3 {
                    if self.out == Output::Web {
                        1
                    } else {
                        0
                    }
                } else {
                    self.res + 1
                }
            }
            90..=194 if x >= 326 => self.rate = (self.rate + 1) % RATES.len(),
            205..=303 if self.out == Output::Web => {
                if x < 314 {
                    self.h265 = !self.h265
                } else if x >= 326 {
                    self.vbr = !self.vbr
                }
            }
            205..=303 if x < 314 => self.mic = !self.mic,
            205..=303 if x >= 326 && self.out == Output::Rtmp => {
                self.target.clear();
                return req("scan");
            }
            386..=453 => {
                if self.out == Output::Rtmp && self.target.is_empty() {
                    return req("scan");
                }
                self.stage = Stage::Confirm;
            }
            _ => return Action::None,
        }
        Action::Redraw
    }
    pub fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Tick(ms) => {
                let changed = self.now / 1000 != *ms / 1000;
                self.now = *ms;
                if changed && self.stage == Stage::Live {
                    Action::Redraw
                } else {
                    Action::None
                }
            }
            Event::Back => self.back(),
            Event::Tap(x, y) => self.tap(*x, *y),
            Event::Hold(310..=619, 358..=451) if self.stage == Stage::Confirm => {
                self.stage = Stage::Loading;
                req(&format!(
                    "{} {} {} {} {}",
                    self.res, self.rate, self.h265 as u8, self.vbr as u8, self.mic as u8
                ))
            }
            Event::Data(k, v) if k == "stream" => self.data(v),
            Event::Data(k, _)
                if k == "preview" && matches!(self.stage, Stage::Live | Stage::Pair) =>
            {
                Action::Redraw
            }
            _ => Action::None,
        }
    }
    fn option(
        &self,
        c: &mut Canvas,
        x: i32,
        y: i32,
        label: &str,
        value: &str,
        color: &str,
        change: bool,
    ) {
        c.card(x, y, 294, 101);
        c.text(x + 20, y + 26, label, 16, DIM, 242);
        c.text(x + 19, y + 66, value, 24, color, 228);
        if change {
            c.center(x + 261, y + 53, "›", 30, DIM, 42);
        }
    }
    fn destination(&self) -> &str {
        match self.out {
            Output::Rtsp => "局域网 · RTSP 8554",
            Output::Web => "浏览器 · 8000 / 8001",
            Output::Rtmp => &self.target,
        }
    }
    pub fn draw(&self, c: &mut Canvas) {
        let encoder = if self.h265 { "H.265" } else { "H.264" };
        match self.stage {
            Stage::Setup => {
                c.header(self.name(), "");
                c.circle(475, 47, 5, DIM);
                c.text(495, 47, "尚未开启", 17, DIM, 119);
                // A setup-only, in-memory selector. No camera, network,
                // destination, microphone, confirmation or start command.
                c.node("resolution", 164, 141, SIZES[self.res], false);
                self.option(c, 20, 91, "视频尺寸", SIZES[self.res], TEXT, true);
                self.option(
                    c,
                    326,
                    91,
                    "目标码率",
                    &format!("{} Mbps", RATES[self.rate]),
                    BLUE,
                    true,
                );
                match self.out {
                    Output::Web => {
                        self.option(c, 20, 204, "编码格式", encoder, TEXT, true);
                        self.option(
                            c,
                            326,
                            204,
                            "码率控制",
                            if self.vbr {
                                "VBR  可变"
                            } else {
                                "CBR  恒定"
                            },
                            MINT,
                            true,
                        );
                    }
                    _ => {
                        self.option(
                            c,
                            20,
                            204,
                            "麦克风",
                            if self.mic { "开启录音" } else { "静音" },
                            if self.mic { AMBER } else { MINT },
                            true,
                        );
                        if self.out == Output::Rtmp {
                            self.option(
                                c,
                                326,
                                204,
                                "直播地址",
                                if self.target.is_empty() {
                                    "扫码设置"
                                } else {
                                    "重新扫描"
                                },
                                BLUE,
                                true,
                            );
                        } else {
                            self.option(c, 326, 204, "本地服务", "RTSP  ·  8554", TEXT, false)
                        }
                    }
                }
                let hint = if !self.note.is_empty() {
                    self.note
                } else if self.out == Output::Rtmp && self.target.is_empty() {
                    "准备直播平台的 RTMP 地址二维码"
                } else {
                    self.destination()
                };
                c.center(
                    320,
                    346,
                    hint,
                    17,
                    if self.note.is_empty() { DIM } else { AMBER },
                    574,
                );
                c.button(
                    20,
                    386,
                    600,
                    67,
                    if self.out == Output::Rtmp && self.target.is_empty() {
                        "打开镜头扫描地址"
                    } else {
                        "检查推流设置"
                    },
                    true,
                );
            }
            Stage::Confirm => {
                c.header("确认视频传输", "");
                c.card(20, 91, 600, 242);
                c.center(320, 130, self.destination(), 21, MINT, 558);
                c.center(
                    320,
                    176,
                    &format!(
                        "{}    {}    {} Mbps",
                        SIZES[self.res], encoder, RATES[self.rate]
                    ),
                    18,
                    DIM,
                    550,
                );
                c.center(
                    320,
                    227,
                    if self.mic {
                        "将打开摄像头和麦克风，传输画面与声音。"
                    } else {
                        "将打开摄像头，只传输画面。"
                    },
                    19,
                    TEXT,
                    565,
                );
                c.center(
                    320,
                    279,
                    if self.out == Output::Rtmp {
                        "RTMP 为明文直播，请确认服务器可信。"
                    } else {
                        "同网设备无需密码即可观看，请确认网络可信。"
                    },
                    17,
                    AMBER,
                    558,
                );
                c.button(20, 358, 270, 93, "取消", false);
                c.button(310, 358, 310, 93, "长按开始传输", true);
            }
            Stage::Pair => {
                c.header("扫描 RTMP 地址", "");
                c.rect(155, 85, 330, 250, 12, MINT);
                c.media(160, 90, 320, 240, "@stream", false);
                c.center(
                    320,
                    362,
                    "扫码后还需确认，30 秒后自动关闭镜头",
                    17,
                    DIM,
                    556,
                );
                c.button(20, 388, 600, 66, "取消扫码", false)
            }
            Stage::Loading => {
                c.header(self.name(), "");
                c.circle(320, 191, 47, CARD);
                c.circle(320, 191, 21, MINT);
                c.circle(320, 191, 13, BG);
                c.center(320, 282, "正在准备视频通道", 22, TEXT, 530);
                c.button(20, 388, 600, 66, "取消", false)
            }
            Stage::Live => {
                c.header(
                    self.name(),
                    if self.out == Output::Rtmp {
                        ""
                    } else if self.show {
                        "隐藏地址"
                    } else {
                        "查看地址"
                    },
                );
                if self.show {
                    c.card(20, 87, 600, 288);
                    if let Some(address) = self.urls.get(self.page) {
                        c.center(
                            320,
                            133,
                            &format!("播放地址   {} / {}", self.page + 1, self.urls.len()),
                            18,
                            DIM,
                            557,
                        );
                        let size = 32;
                        for (i, chunk) in address.as_bytes().chunks(size).take(5).enumerate() {
                            c.center(
                                320,
                                179 + 30 * i as i32,
                                std::str::from_utf8(chunk).unwrap_or(""),
                                20,
                                MINT,
                                562,
                            );
                        }
                        if self.urls.len() > 1 {
                            c.center(320, 346, "点按卡片切换地址", 16, DIM, 540)
                        }
                    } else {
                        c.center(320, 231, "暂无可用地址，请检查网络", 19, AMBER, 550)
                    }
                } else {
                    c.rect(20, 87, 384, 288, 0, "#0B1924");
                    let h = if self.res == 0 { 288 } else { 216 };
                    c.media(20, 87 + (288 - h) / 2, 384, h, "@stream", false);
                    c.card(414, 87, 206, 288);
                    c.circle(449, 126, 6, RED);
                    c.text(470, 126, "传输中", 17, TEXT, 130);
                    let secs = self.now.saturating_sub(self.start) / 1000;
                    c.center(
                        517,
                        172,
                        &format!("{:02}:{:02}:{:02}", secs / 3600, secs / 60 % 60, secs % 60),
                        24,
                        MINT,
                        180,
                    );
                    c.center(517, 229, SIZES[self.res], 17, DIM, 180);
                    c.center(
                        517,
                        268,
                        &format!("{encoder} · {} M", RATES[self.rate]),
                        16,
                        DIM,
                        180,
                    );
                    c.center(
                        517,
                        328,
                        if self.mic {
                            "含麦克风"
                        } else {
                            "无声视频"
                        },
                        17,
                        if self.mic { AMBER } else { DIM },
                        176,
                    )
                }
                c.button(20, 388, 600, 66, "停止传输", true);
            }
        }
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn each_stream_requires_approval() {
        for out in [Output::Rtsp, Output::Web, Output::Rtmp] {
            let mut m = Publish::new(out);
            assert_eq!(m.event(&Event::Hold(500, 406)), Action::None);
            if out == Output::Rtmp {
                assert_eq!(m.tap(474, 242), req("scan"));
                m.data("target\nexample.org:1935");
            }
            assert_eq!(m.tap(500, 420), Action::Redraw);
            assert_eq!(m.tap(500, 420), Action::None);
            assert_eq!(
                m.event(&Event::Hold(500, 420)),
                req(if out == Output::Web {
                    "1 2 0 0 0"
                } else {
                    "0 1 0 0 0"
                })
            );
            assert_eq!(m.event(&Event::Hold(500, 420)), Action::None);
            m.data("running\nhttp://192.168.1.1:8000");
            assert_eq!(m.back(), req("stop"));
            m.data("off");
            assert!(m.target.is_empty() && !m.mic);
            assert_eq!(m.back(), Action::Home);
        }
    }
    #[test]
    fn configure_and_reset() {
        let mut m = Publish::new(Output::Web);
        m.tap(440, 228);
        m.tap(120, 229);
        assert!(m.h265 && m.vbr && !m.mic);
        let mut m = Publish::new(Output::Rtsp);
        m.tap(122, 237);
        assert!(m.mic);
        m.data("error");
        assert!(!m.mic && m.stage == Stage::Setup);
    }
}
