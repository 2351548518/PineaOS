use pinea_sdk::{Raster, Action, Canvas, Event, AMBER, CARD, DIM, MINT, TEXT};

pinea_sdk::application!(Monitor, "desktop_monitor", Monitor::default());
const BLUE: &str = "#91CCFF";
const DARK: &str = "#163745";
const ROSE: &str = "#FF9E89";
#[derive(Default, PartialEq)]
enum View {
    #[default]
    Local,
    Peer,
    Sources,
    Scan,
    Ready,
}
#[derive(Default)]
struct Reading {
    memory: [u64; 4],
    traffic: [u64; 2],
    temp: i32,
    clock: String,
    load: Vec<u8>,
}

impl Reading {
    fn parse(s: &str) -> Option<Self> {
        let mut fields = s.split_whitespace();
        let mut v = [0; 6];
        for p in &mut v {
            *p = fields.next()?.parse().ok()?
        }
        let temp = fields.next()?.parse().ok()?;
        let clock = fields.next()?.to_owned();
        let load = fields
            .take(65)
            .map(str::parse::<u8>)
            .collect::<Result<Vec<_>, _>>()
            .ok()?;
        if v[1] == 0
            || v[0] > v[1]
            || v[2] > v[3]
            || load.is_empty()
            || load.iter().any(|&p| p > 100)
        {
            return None;
        }
        Some(Self {
            memory: [v[0], v[1], v[2], v[3]],
            traffic: [v[4], v[5]],
            temp,
            clock,
            load,
        })
    }
}

fn bytes(n: u64) -> String {
    let mut x = n as f64;
    for u in ["B", "K", "M", "G", "T", "P"] {
        if x < 1024.0 {
            return format!("{x:.1} {u}");
        }
        x /= 1024.;
    }
    format!("{x:.1} E")
}
fn req(k: &str) -> Action {
    Action::Request("monitor".into(), k.into())
}
fn ink(p: u8) -> &'static str {
    match p {
        0..=54 => MINT,
        55..=84 => AMBER,
        _ => ROSE,
    }
}

#[derive(Default)]
struct Monitor {
    view: View,
    last: Option<Reading>,
    series: std::collections::VecDeque<u8>,
    target: String,
    error: &'static str,
    cores: bool,
}
impl Monitor {
    fn reset(&mut self, v: View) {
        self.error = "";
        self.cores = false;
        self.view = v;
        self.last = None;
        self.series.clear();
    }
    fn back(&mut self) -> Action {
        if self.cores {
            self.cores = false;
            return Action::Redraw;
        }
        match self.view {
            View::Ready | View::Scan => req("off"),
            View::Sources => req("local"),
            View::Local | View::Peer => Action::Home,
        }
    }
    fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Back | Event::Tap(0..=83, 0..=80) => self.back(),
            Event::Tap(444..=623, 18..=77) => req(if self.view == View::Sources {
                "local"
            } else {
                "off"
            }),
            Event::Tap(x, y) => {
                let (x, y) = (*x, *y);
                match self.view {
                    View::Local | View::Peer if (85..240).contains(&y) && self.last.is_some() => {
                        self.cores = !self.cores;
                        Action::Redraw
                    }
                    View::Sources if (20..620).contains(&x) => match y {
                        97..=186 => req("local"),
                        197..=284 => req("scan"),
                        295..=382 => req("saved"),
                        _ => Action::None,
                    },
                    View::Ready if (360..449).contains(&y) && (20..620).contains(&x) => {
                        req(if x < 315 { "connect" } else { "save" })
                    }
                    _ => Action::None,
                }
            }
            Event::Data(k, v) => {
                match k.as_str() {
                    "metrics" if matches!(self.view, View::Local | View::Peer) => {
                        let Some(d) = Reading::parse(v) else {
                            return Action::None;
                        };
                        if self.series.len() >= 60 {
                            self.series.pop_front();
                        }
                        self.series.push_back(d.load[0]);
                        self.last = Some(d)
                    }
                    "target" => {
                        self.reset(View::Ready);
                        self.target = v.clone()
                    }
                    "mode" => self.reset(match v.as_str() {
                        "scan" => View::Scan,
                        "local" => View::Local,
                        "peer" => View::Peer,
                        _ => View::Sources,
                    }),
                    "fault" => {
                        self.reset(View::Sources);
                        self.error = match v.as_str() {
                            "timeout" => "扫码已超时，镜头已关闭",
                            "camera" => "无法打开镜头，请检查占用",
                            "missing" => "没有已保存地址，请先扫码",
                            "address" => "需要局域网 HTTP 地址和端口",
                            "save" => "保存失败，请选择仅连接",
                            "peer" => "无法读取数据，请检查电脑端服务",
                            _ => "读取本机数据失败，请重试",
                        }
                    }
                    "preview" if self.view == View::Scan => {}
                    _ => return Action::None,
                }
                Action::Redraw
            }
            _ => Action::None,
        }
    }
    fn draw(&self, c: &mut Canvas) {
        match self.view {
            View::Sources => {
                c.header("选择设备", "返回本机");
                for (i, (title, hint)) in [
                    ("这台松果 CAM", "板载处理器、内存、温度与网速"),
                    ("扫码添加电脑", "打开镜头 · 仅解析局域网地址"),
                    ("上次保存的电脑", "核对地址后再连接"),
                ]
                .iter()
                .enumerate()
                {
                    let y = 97 + 99 * i as i32;
                    c.card(20, y, 600, 87);
                    c.circle(55, y + 44, 9, [MINT, BLUE, AMBER][i]);
                    c.text(83, y + 28, title, 21, TEXT, 450);
                    c.text(83, y + 59, hint, 16, DIM, 490);
                    c.center(580, y + 43, "›", 30, DIM, 40)
                }
                c.center(320, 428, self.error, 18, AMBER, 565)
            }
            View::Scan => {
                c.header("扫描电脑地址", "关闭镜头");
                c.rect(154, 88, 332, 252, 19, MINT);
                c.media(160, 94, 320, 240, "@pair", false);
                c.center(320, 382, "请展示电脑监视器的地址二维码", 20, TEXT, 575);
                c.center(
                    320,
                    425,
                    "例如 http://192.168.1.20:9999   ·   30 秒后关闭",
                    16,
                    DIM,
                    600,
                )
            }
            View::Ready => {
                c.header("连接电脑", "取消");
                c.card(20, 100, 600, 226);
                c.center(320, 147, "监视器地址", 18, DIM, 540);
                c.center(320, 201, &self.target, 32, MINT, 556);
                c.center(
                    320,
                    259,
                    "每秒读取一次设备状态 · HTTP 明文传输",
                    18,
                    TEXT,
                    556,
                );
                c.center(320, 293, "请核对地址并仅连接可信电脑", 16, AMBER, 556);
                c.button(20, 360, 285, 85, "仅连接", false);
                c.button(325, 360, 295, 85, "保存并连接", true)
            }
            _ => self.dashboard(c),
        }
    }
    fn dashboard(&self, c: &mut Canvas) {
        c.header("性能监视器", "切换设备");
        let Some(d) = &self.last else {
            c.center(320, 229, "正在读取首个样本", 22, DIM, 510);
            c.center(
                320,
                275,
                if self.view == View::Peer {
                    &self.target
                } else {
                    "本机"
                },
                18,
                MINT,
                520,
            );
            return;
        };
        let p = d.load[0];
        c.card(20, 88, 600, 150);
        c.text(
            41,
            119,
            if self.cores {
                "CPU  ·  分核"
            } else {
                "CPU  ·  60 秒"
            },
            16,
            DIM,
            160,
        );
        c.text(39, 166, &format!("{p}%"), 39, ink(p), 158);
        let heat = if d.temp < 0 {
            "温度未知".into()
        } else {
            format!("{:.1} ℃", d.temp as f32 / 10.)
        };
        c.text(
            42,
            208,
            &heat,
            19,
            if d.temp > 800 { ROSE } else { DIM },
            157,
        );
        for y in [116, 165, 213] {
            c.line(204, y, 592, y, 1, "#315769");
        }
        if self.cores {
            let cpu = if d.load.len() > 1 {
                &d.load[1..]
            } else {
                &d.load
            };
            let step = 388 / cpu.len() as i32;
            for (i, v) in cpu.iter().enumerate() {
                let h = (*v as i32).max(2);
                c.rect(206 + i as i32 * step, 214 - h, step - 3, h, 4, ink(*v));
            }
        } else {
            for (i, v) in self.series.iter().rev().enumerate() {
                let h = (*v as i32).max(2);
                c.rect(588 - i as i32 * 6, 214 - h, 4, h, 2, ink(*v))
            }
        }
        for i in 0..2 {
            let x = 20 + 305 * i as i32;
            let (used, total) = (d.memory[2 * i], d.memory[2 * i + 1]);
            c.card(x, 249, 295, 102);
            c.text(x + 18, 273, ["运行内存", "交换空间"][i], 16, DIM, 120);
            if total > 0 {
                let ratio = used as f64 / total as f64;
                c.center(x + 232, 274, &format!("{:.0}%", ratio * 100.), 18, TEXT, 87);
                c.rect(x + 18, 296, 259, 8, 4, DARK);
                c.rect(
                    x + 18,
                    296,
                    (259. * ratio) as i32,
                    8,
                    4,
                    if i == 0 { BLUE } else { AMBER },
                );
                c.text(
                    x + 18,
                    326,
                    &format!("{} / {}", bytes(used), bytes(total)),
                    17,
                    TEXT,
                    260,
                );
            } else {
                c.text(x + 18, 315, "未启用", 17, DIM, 250)
            }
        }
        c.rect(20, 360, 600, 54, 18, CARD);
        for (i, label) in ["下载", "上传"].iter().enumerate() {
            let x = 39 + 305 * i as i32;
            c.text(x, 387, label, 16, if i == 0 { BLUE } else { MINT }, 57);
            c.text(
                x + 68,
                387,
                &format!("{}/s", bytes(d.traffic[i])),
                20,
                TEXT,
                178,
            )
        }
        c.circle(34, 441, 5, MINT);
        c.text(
            50,
            441,
            if self.view == View::Peer {
                &self.target
            } else {
                "松果 CAM  ·  本机"
            },
            16,
            DIM,
            380,
        );
        c.center(539, 441, &d.clock, 18, TEXT, 140);
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn live_samples_are_bounded() {
        let mut m = Monitor::default();
        for _ in 0..100 {
            m.event(&Event::Data(
                "metrics".into(),
                "24 92 0 0 22 11 450 08:42:38 25 12 35".into(),
            ));
        }
        assert_eq!(m.series.len(), 60);
        assert_eq!(m.last.unwrap().load, vec![25, 12, 35]);
        assert!(Reading::parse("0 1 0 0 3 4 432 08:00:12 101").is_none());
    }
    #[test]
    fn pairing_needs_a_second_action() {
        let mut m = Monitor::default();
        assert_eq!(m.event(&Event::Tap(500, 48)), req("off"));
        m.event(&Event::Data("mode".into(), "off".into()));
        assert_eq!(m.event(&Event::Tap(200, 240)), req("scan"));
        assert_eq!(
            m.event(&Event::Data("target".into(), "10.0.0.2:9000".into())),
            Action::Redraw
        );
        assert_eq!(m.event(&Event::Back), req("off"));
    }
}
