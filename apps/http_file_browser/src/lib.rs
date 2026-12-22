use pinea_sdk::{Raster, Action, Canvas, Event, AMBER, MINT, TEXT, DIM};
pinea_sdk::application!(Share, "http_file_browser", Share::default());
const LOCATIONS: [&str; 3] = ["交换目录", "全部照片", "全部录像"];
const PATHS: [&str; 3] = [
    "/maixapp/share/transfer",
    "/maixapp/share/picture",
    "/maixapp/share/video",
];
const BLUE: &str = "#92D4FF";
fn req(v: &str) -> Action {
    Action::Request("share".into(), v.into())
}
#[derive(Default)]
struct Share {
    checked: bool,
    armed: bool,
    port: usize,
    network: usize,
    folder: usize,
    ips: Vec<String>,
    url: String,
    pin: String,
    notice: &'static str,
    ttl: u64,
    count: u64,
    bytes: u64,
}
impl Share {
    fn back(&mut self) -> Action {
        if self.armed {
            self.armed = false;
            return Action::Redraw;
        }
        if self.url.is_empty() {
            Action::Home
        } else {
            req("stop")
        }
    }
    fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Back | Event::Tap(0..=83, 0..=79) => self.back(),
            Event::Tick(_) if !self.checked => {
                self.checked = true;
                req("addresses")
            }
            Event::Data(k, v) if k == "addresses" => {
                self.network = 0;
                self.ips = v.lines().take(8).map(str::to_string).collect();
                self.notice = if self.ips.is_empty() {
                    "无可用局域网地址，请检查 USB 或无线网络"
                } else {
                    ""
                };
                Action::Redraw
            }
            Event::Data(k, v) if k == "sharing" => {
                self.pin.clear();
                self.url.clear();
                self.armed = false;
                let mut fields = v.split_whitespace();
                self.notice = match fields.next().unwrap_or_default() {
                    "on" => {
                        self.url = fields.next().unwrap_or_default().into();
                        self.pin = fields.next().unwrap_or_default().into();
                        self.ttl = 900;
                        self.count = 0;
                        self.bytes = 0;
                        ""
                    }
                    "off" => "共享已停止，配对码已失效",
                    "expired" => "共享时限已到或服务已停止",
                    "network" => "网络有变化，请刷新地址",
                    _ => "启动失败，请检查目录或切换端口",
                };
                Action::Redraw
            }
            Event::Data(k, v) if k == "traffic" && !self.url.is_empty() => {
                let mut a = v.split_whitespace().map(|n| n.parse::<u64>().unwrap_or(0));
                self.ttl = a.next().unwrap_or(0);
                self.count = a.next().unwrap_or(0);
                self.bytes = a.next().unwrap_or(0);
                Action::Redraw
            }
            Event::Tap(x, y)
                if !self.url.is_empty() && (20..620).contains(x) && (380..455).contains(y) =>
            {
                req("stop")
            }
            Event::Hold(320..=620, 365..=446) if self.armed && !self.ips.is_empty() => {
                self.armed = false;
                req(&format!(
                    "{} {} {}",
                    self.network,
                    self.folder,
                    8000 + self.port
                ))
            }
            Event::Tap(20..=290, 365..=446) if self.armed => self.back(),
            Event::Tap(x, y) if self.url.is_empty() && !self.armed && (20..620).contains(x) => {
                match y {
                    15..=78 if *x > 445 => return req("addresses"),
                    96..=170 if !self.ips.is_empty() => {
                        self.network = (self.network + 1) % self.ips.len()
                    }
                    184..=261 => self.folder = ((*x - 20) / 200).clamp(0, 2) as usize,
                    273..=342 => self.port = (self.port + 1) % 10,
                    382..=454 if !self.ips.is_empty() => self.armed = true,
                    _ => return Action::None,
                }
                self.notice = "";
                Action::Redraw
            }
            _ => Action::None,
        }
    }
    fn draw(&self, c: &mut Canvas) {
        let ip = self
            .ips
            .get(self.network)
            .map(String::as_str)
            .unwrap_or("暂未连接");
        if !self.url.is_empty() {
            c.header("共享进行中", "");
            c.circle(481, 47, 6, MINT);
            c.text(
                504,
                47,
                &format!("{:02}:{:02}", self.ttl / 60, self.ttl % 60),
                23,
                MINT,
                117,
            );
            c.card(20, 95, 600, 199);
            c.center(320, 130, "在同一网络的浏览器中输入", 16, DIM, 557);
            c.center(320, 173, &self.url, 28, TEXT, 557);
            c.line(50, 205, 590, 205, 1, "#356071");
            c.text(72, 249, "配对码", 18, DIM, 140);
            let code = self
                .pin
                .get(..4)
                .zip(self.pin.get(4..))
                .map(|(a, b)| format!("{a}  {b}"))
                .unwrap_or_default();
            c.center(372, 248, &code, 36, MINT, 374);
            c.center(
                320,
                334,
                &format!(
                    "{}    ·    {} 活动请求    ·    已发送 {:.1} MiB",
                    LOCATIONS[self.folder],
                    self.count,
                    self.bytes as f64 / 1048576.
                ),
                18,
                TEXT,
                572,
            );
            c.button(20, 380, 600, 74, "停止共享", true);
            return;
        }
        if self.armed {
            c.header("确认只读共享", "");
            c.card(20, 90, 600, 245);
            c.center(320, 124, LOCATIONS[self.folder], 22, MINT, 552);
            c.center(320, 166, PATHS[self.folder], 18, TEXT, 551);
            c.center(
                320,
                206,
                &format!("{ip}    ·    {}", 8000 + self.port),
                17,
                BLUE,
                542,
            );
            c.center(
                320,
                255,
                "持码者可预览和下载该目录中的文件。",
                18,
                TEXT,
                553,
            );
            c.center(
                320,
                295,
                "HTTP 明文传输，仅限可信网络。15 分钟后停止。",
                17,
                AMBER,
                562,
            );
            c.button(20, 365, 270, 81, "取消", false);
            c.button(320, 365, 300, 81, "长按开始共享", true);
            return;
        }
        c.header("文件共享", "刷新地址");
        c.card(20, 96, 600, 74);
        c.text(42, 132, "网络", 17, DIM, 80);
        c.text(145, 132, ip, 19, TEXT, 390);
        c.center(578, 132, "›", 30, BLUE, 44);
        for i in 0..3 {
            c.button(
                22 + i * 200,
                184,
                194,
                76,
                LOCATIONS[i as usize],
                i as usize == self.folder,
            );
        }
        c.card(20, 273, 600, 69);
        c.text(42, 308, "端口", 17, DIM, 80);
        c.text(145, 308, &format!("{}", 8000 + self.port), 20, TEXT, 300);
        c.center(578, 308, "›", 30, BLUE, 44);
        c.center(
            320,
            361,
            if self.notice.is_empty() {
                PATHS[self.folder]
            } else {
                self.notice
            },
            16,
            if self.notice.is_empty() { DIM } else { AMBER },
            563,
        );
        c.button(
            20,
            382,
            600,
            72,
            if self.ips.is_empty() {
                "等待可用网络"
            } else {
                "检查共享范围"
            },
            !self.ips.is_empty(),
        )
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn explicit_hold() {
        let mut s = Share::default();
        assert_eq!(s.event(&Event::Tick(0)), req("addresses"));
        assert_eq!(s.event(&Event::Hold(442, 403)), Action::None);
        s.event(&Event::Data("addresses".into(), "usb0    10.0.0.2".into()));
        s.event(&Event::Tap(510, 222));
        s.event(&Event::Tap(110, 316));
        s.event(&Event::Tap(313, 419));
        assert_eq!(s.event(&Event::Tap(414, 411)), Action::None);
        assert_eq!(s.event(&Event::Hold(430, 402)), req("0 2 8001"));
        assert_eq!(s.event(&Event::Hold(430, 402)), Action::None);
        s.event(&Event::Data(
            "sharing".into(),
            "on http://10.0.0.2:8001 12345678".into(),
        ));
        assert_eq!(s.event(&Event::Back), req("stop"));
        s.event(&Event::Data("sharing".into(), "off".into()));
        assert!(s.pin.is_empty());
        assert_eq!(s.event(&Event::Back), Action::Home)
    }
}
