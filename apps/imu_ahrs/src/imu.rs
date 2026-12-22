//! IMU attitude, presentation and nonblocking calibration. SDK I/O is the
//! only function of imu_adapter.py. Rotations use the Maix X/Y/Z convention.
use crate::{Action, Canvas, Event, BG, TEXT, DIM, MINT, AMBER};

type Vec3 = [f64; 3];
const X: &str = "#EAF5FF";
const Y: &str = "#FF978D";
const GRID: &str = "#38586A";
const ZERO: Vec3 = [0.; 3];

fn unit(v: Vec3) -> Option<Vec3> {
    let n = v.iter().map(|a| a * a).sum::<f64>().sqrt();
    (n > 1e-8 && n.is_finite()).then(|| v.map(|x| x / n))
}

fn cross([a, b, c]: Vec3, [x, y, z]: Vec3) -> Vec3 {
    [b * z - c * y, c * x - a * z, a * y - b * x]
}

#[derive(Clone, Copy)]
struct Sample {
    ms: u64,
    acc: Vec3,
    dps: Vec3,
    mag: Vec3,
    temp: f64,
}

impl Sample {
    fn parse(data: &str) -> Option<Self> {
        let mut words = data.split_ascii_whitespace();
        let ms = words.next()?.parse().ok()?;
        let mut v = [0f64; 10];
        for a in &mut v {
            *a = words.next()?.parse().ok()?;
            if !a.is_finite() || a.abs() > 100_000. {
                return None;
            }
        }
        if words.next().is_some() {
            return None;
        }
        Some(Self {
            ms,
            acc: [v[0], v[1], v[2]],
            dps: [v[3], v[4], v[5]],
            mag: [v[6], v[7], v[8]],
            temp: v[9],
        })
    }
}

#[derive(Clone, Copy)]
struct Attitude {
    q: [f64; 4],
    integral: Vec3,
}

impl Attitude {
    fn start(s: &Sample) -> Option<Self> {
        let [a, b, c] = unit(s.acc)?;
        let rx = b.atan2(c);
        let ry = (-a).atan2(b.hypot(c));
        let rz = if let Some([x, y, z]) = unit(s.mag) {
            let (sx, cx) = rx.sin_cos();
            let (sy, cy) = ry.sin_cos();
            -(y * cx - z * sx).atan2(x * cy + (y * sx + z * cx) * sy)
        } else {
            0.
        };
        let (sx, cx) = (rx / 2.).sin_cos();
        let (sy, cy) = (ry / 2.).sin_cos();
        let (sz, cz) = (rz / 2.).sin_cos();
        Some(Self {
            q: [
                cx * cy * cz + sx * sy * sz,
                sx * cy * cz - cx * sy * sz,
                cx * sy * cz + sx * cy * sz,
                cx * cy * sz - sx * sy * cz,
            ],
            integral: ZERO,
        })
    }

    // Device -> earth matrix. Its third row is gravity in device coordinates.
    fn matrix(&self) -> [Vec3; 3] {
        let [w, x, y, z] = self.q;
        [
            [
                1. - 2. * (y * y + z * z),
                2. * (x * y - w * z),
                2. * (x * z + w * y),
            ],
            [
                2. * (x * y + w * z),
                1. - 2. * (x * x + z * z),
                2. * (y * z - w * x),
            ],
            [
                2. * (x * z - w * y),
                2. * (y * z + w * x),
                1. - 2. * (x * x + y * y),
            ],
        ]
    }

    // Mahony PI feedback. A six-axis board has no magnetic north reference.
    fn step(&mut self, s: &Sample, dt: f64) {
        let m = self.matrix();
        let mut e = unit(s.acc).map_or(ZERO, |v| cross(v, m[2]));
        if let Some([a, b, c]) = unit(s.mag) {
            let [hx, hy, hz] = m.map(|r| a * r[0] + b * r[1] + c * r[2]);
            let horizontal = hx.hypot(hy);
            let direction = std::array::from_fn(|k| horizontal * m[0][k] + hz * m[2][k]);
            let em = cross([a, b, c], direction);
            for k in 0..3 {
                e[k] += em[k]
            }
        }
        let [i, j, k]: Vec3 = std::array::from_fn(|d| {
            self.integral[d] = (self.integral[d] + 0.01 * dt * e[d]).clamp(-0.05, 0.05);
            (s.dps[d].to_radians() + 2. * e[d] + self.integral[d]) * dt * 0.5
        });
        let [w, x, y, z] = self.q;
        let q = [
            w - x * i - y * j - z * k,
            x + w * i + y * k - z * j,
            y + w * j + z * i - x * k,
            z + w * k + x * j - y * i,
        ];
        let mag = q.iter().map(|v| v * v).sum::<f64>().sqrt();
        self.q = q.map(|v| v / mag);
    }

    fn euler(&self, camera: bool) -> Vec3 {
        let m = self.matrix();
        [
            m[2][1].atan2(m[2][2]).to_degrees() - if camera { 90. } else { 0. },
            (-m[2][0]).clamp(-1., 1.).asin().to_degrees(),
            m[1][0].atan2(m[0][0]).to_degrees(),
        ]
    }
}

// Calibration runs in the regular sample stream, so cancel and back remain
// responsive. Until the final SDK save request, no sensor settings change.
#[derive(Default)]
struct Bias {
    n: u32,
    mean: Vec3,
    m2: Vec3,
    gravity: Option<Vec3>,
}

impl Bias {
    fn add(&mut self, s: &Sample) -> bool {
        let Some(g) = unit(s.acc) else { return false };
        let start = self.gravity.get_or_insert(g);
        if (0..3).any(|i| (start[i] - g[i]).abs() > 0.13 || s.dps[i].abs() > 10.) {
            return false;
        }
        self.n += 1;
        for i in 0..3 {
            let delta = s.dps[i] - self.mean[i];
            self.mean[i] += delta / self.n as f64;
            self.m2[i] += delta * (s.dps[i] - self.mean[i]);
        }
        true
    }
    fn stable(&self) -> bool {
        self.n >= 50 && self.m2.iter().all(|v| *v / (self.n as f64) < 0.64)
    }
}

#[derive(PartialEq, Debug, Clone, Copy)]
enum Mode {
    Display,
    Confirm,
    Collect,
    Saving,
    Success,
    Failed,
}

pub struct Imu {
    mode: Mode,
    camera: bool,
    paused: bool,
    unavailable: bool,
    attitude: Option<Attitude>,
    last: u64,
    paint: u64,
    dt: u64,
    temp: f64,
    north: bool,
    since: u64,
    bias: Bias,
}

impl Imu {
    pub fn new() -> Self {
        Self {
            mode: Mode::Display,
            camera: false,
            paused: false,
            unavailable: false,
            attitude: None,
            last: 0,
            paint: 0,
            dt: 0,
            temp: 0.,
            north: false,
            since: 0,
            bias: Bias::default(),
        }
    }

    fn sample(&mut self, data: &str) -> Action {
        let Some(s) = Sample::parse(data) else {
            if self.mode == Mode::Collect || self.mode == Mode::Confirm {
                self.mode = Mode::Failed
            }
            if self.unavailable {
                return Action::None;
            }
            self.unavailable = true;
            self.attitude = None;
            self.paused = false;
            return Action::Redraw;
        };
        if s.ms <= self.last && self.attitude.is_some() {
            return Action::None;
        }
        let was_ready = self.attitude.is_some();
        let reconnect = self.unavailable;
        self.unavailable = false;
        self.dt = s.ms.saturating_sub(self.last);
        self.last = s.ms;
        self.temp = s.temp;
        self.north = unit(s.mag).is_some();
        if let Some(filter) = self.attitude.as_mut().filter(|_| self.dt < 300) {
            filter.step(&s, self.dt as f64 / 1000.);
        } else {
            self.attitude = Attitude::start(&s);
            self.dt = 0;
        }
        if self.mode == Mode::Collect {
            let elapsed = self.last.saturating_sub(self.since);
            if self.dt == 0 || elapsed >= 6000 && !self.bias.add(&s) {
                self.mode = Mode::Failed;
                return Action::Redraw;
            }
            if elapsed >= 16_000 {
                if !self.bias.stable() {
                    self.mode = Mode::Failed;
                    return Action::Redraw;
                }
                self.mode = Mode::Saving;
                let [x, y, z] = self.bias.mean;
                return Action::Request("imu_bias".into(), format!("{x:.8} {y:.8} {z:.8}"));
            }
        }
        if reconnect || was_ready != self.attitude.is_some() {
            self.paint = self.last;
            return Action::Redraw;
        }
        if self.paused || !matches!(self.mode, Mode::Display | Mode::Collect) {
            return Action::None;
        }
        let moving = s.dps.iter().any(|a| a.abs() > 1.5);
        let period = if self.mode == Mode::Collect {
            100
        } else if moving {
            40
        } else {
            150
        };
        if self.last.saturating_sub(self.paint) >= period {
            self.paint = self.last;
            return Action::Redraw;
        }
        Action::None
    }

    fn back(&mut self) -> Action {
        if self.mode == Mode::Display {
            return Action::Home;
        }
        self.mode = Mode::Display;
        self.bias = Bias::default();
        Action::Redraw
    }

    pub fn event(&mut self, e: &Event) -> Action {
        match e {
            Event::Data(key, data) if key == "sample" => self.sample(data),
            Event::Data(key, data) if key == "imu_open" => {
                self.unavailable = data != "ok";
                self.attitude = None;
                Action::Redraw
            }
            Event::Data(key, data) if key == "imu_bias" && self.mode == Mode::Saving => {
                self.mode = if data == "ok" {
                    Mode::Success
                } else {
                    Mode::Failed
                };
                self.attitude = None;
                self.bias = Bias::default();
                Action::Redraw
            }
            Event::Back => self.back(),
            Event::Tap(x, y) => self.tap(*x, *y),
            _ => Action::None,
        }
    }

    fn tap(&mut self, x: i32, y: i32) -> Action {
        let left = (12..81).contains(&x) && (16..81).contains(&y);
        let right = (448..625).contains(&x) && (16..81).contains(&y);
        let bottom = (403..458).contains(&y);
        // This is also the system's protected area for physical calibration.
        let calibrate = (525..624).contains(&x) && (411..458).contains(&y);
        if left || (bottom && (18..148).contains(&x)) {
            return self.back();
        }
        if self.mode != Mode::Display {
            if right {
                return self.back();
            }
            if self.mode == Mode::Confirm && calibrate && self.last.saturating_sub(self.since) > 400
            {
                self.since = self.last;
                self.mode = Mode::Collect;
                self.bias = Bias::default();
                return Action::Redraw;
            }
            return Action::None;
        }
        if self.unavailable || self.attitude.is_none() {
            if right {
                return Action::Request("imu_open".into(), String::new());
            }
        } else if right {
            self.paused = !self.paused;
            return Action::Redraw;
        } else if bottom && (170..473).contains(&x) {
            self.camera = !self.camera;
            return Action::Redraw;
        } else if calibrate {
            self.mode = Mode::Confirm;
            self.since = self.last;
            self.paused = false;
            return Action::Redraw;
        }
        Action::None
    }

    fn calibration(&self, c: &mut Canvas) {
        let elapsed = self.last.saturating_sub(self.since);
        let collecting = self.mode == Mode::Collect;
        let remaining = if elapsed < 6000 {
            6000 - elapsed
        } else {
            16_000u64.saturating_sub(elapsed)
        };
        let (title, hint) = match self.mode {
            Mode::Confirm => (
                "要校准陀螺仪吗？",
                "请平放设备。倒计时 6 秒，采集 10 秒后保存校准值。",
            ),
            Mode::Collect if elapsed < 6000 => (
                "请将设备放在桌面上",
                "倒计时结束后自动开始，期间请勿移动设备。",
            ),
            Mode::Collect => ("正在校准陀螺仪", "请保持静止。需要移动时，请先取消。"),
            Mode::Saving => ("正在保存", "正在读取校准结果。"),
            Mode::Success => ("校准完成", "已保存校准值，姿态解算已重新开始。"),
            _ => ("校准未完成", "请检查传感器和存储，保持设备静止后重试。"),
        };
        let close = if matches!(self.mode, Mode::Confirm | Mode::Collect) {
            "取消"
        } else {
            "返回"
        };
        c.header("姿态解算", close);
        c.card(18, 95, 604, 288);
        c.center(320, 167, title, 28, TEXT, 562);
        c.center(320, 228, hint, 19, DIM, 558);
        if collecting {
            c.center(
                320,
                288,
                &format!("{} 秒", (remaining + 999) / 1000),
                25,
                MINT,
                280,
            );
            c.rect(75, 333, 490, 9, 4, GRID);
            let px = (elapsed.min(16000) * 490 / 16000) as i32;
            if px > 0 {
                c.rect(75, 333, px, 9, 4, MINT)
            }
        }
        c.button(18, 404, 130, 53, close, false);
        if self.mode == Mode::Confirm {
            c.button(525, 411, 98, 46, "开始", true)
        }
    }

    pub fn draw(&self, c: &mut Canvas) {
        if self.mode != Mode::Display {
            self.calibration(c);
            return;
        }
        let ready = self.attitude.is_some();
        c.header(
            "姿态解算",
            if !ready {
                "重新连接"
            } else if self.paused {
                "继续显示"
            } else {
                "暂停显示"
            },
        );
        c.button(18, 404, 130, 53, "退出", false);
        let Some(filter) = self.attitude else {
            c.card(18, 96, 604, 286);
            c.center(
                320,
                212,
                if self.unavailable {
                    "姿态传感器不可用"
                } else {
                    "正在读取姿态传感器"
                },
                26,
                TEXT,
                550,
            );
            c.center(320, 270, "可点右上角重新连接，或返回桌面", 18, DIM, 550);
            return;
        };
        let axis = if self.camera {
            "镜头坐标"
        } else {
            "设备坐标"
        };
        let angles = filter.euler(self.camera);
        let colors = [X, Y, MINT];
        c.card(18, 94, 302, 292);
        c.text(37, 119, axis, 17, DIM, 144);
        c.center(
            250,
            119,
            if self.paused {
                "已暂停"
            } else if self.north {
                "磁力计"
            } else {
                "相对航向"
            },
            15,
            if self.paused { AMBER } else { MINT },
            112,
        );
        let (cx, cy) = (169, 253);
        c.circle(cx, cy, 116, GRID);
        c.circle(cx, cy, 115, BG);
        for i in 0..24 {
            let (sin, cos) = (i as f64 * std::f64::consts::PI / 12.).sin_cos();
            let r = if i % 6 == 0 { 102. } else { 110. };
            c.line(
                cx + (cos * r) as i32,
                cy + (sin * r) as i32,
                cx + (cos * 115.) as i32,
                cy + (sin * 115.) as i32,
                2,
                GRID,
            );
        }
        c.line(cx - 95, cy, cx + 95, cy, 1, GRID);
        c.line(cx, cy - 95, cx, cy + 95, 1, GRID);
        let matrix = filter.matrix();
        let mut pts = [(0i32, 0i32); 3];
        for i in 0..3 {
            let (j, sign) = if self.camera {
                [(0, 1.), (2, -1.), (1, 1.)][i]
            } else {
                (i, 1.)
            };
            pts[i] = (
                cx + (sign * matrix[0][j] * 83.).round() as i32,
                cy - (sign * matrix[2][j] * 83.).round() as i32,
            );
        }
        let (p, q) = if self.camera {
            (pts[0], pts[2])
        } else {
            (pts[0], pts[1])
        };
        c.line(p.0, p.1, q.0, q.1, 1, DIM);
        for (i, (x, y)) in pts.into_iter().enumerate() {
            let (dx, dy) = (x - cx, y - cy);
            let offset = if dx.abs() + dy.abs() < 9 {
                (-12, 12)
            } else if dx.abs() > dy.abs() {
                (14 * dx.signum(), 0)
            } else {
                (0, 14 * dy.signum())
            };
            c.line(cx, cy, x, y, 5, colors[i]);
            c.circle(x, y, 5, colors[i]);
            c.center(
                x + offset.0,
                y + offset.1,
                ["X", "Y", "Z"][i],
                15,
                colors[i],
                22,
            );
        }
        c.circle(cx, cy, 5, TEXT);
        c.card(333, 94, 289, 292);
        for (i, label) in ["俯仰 X", "横滚 Y", "偏航 Z"].iter().enumerate() {
            let y = 134 + 67 * i as i32;
            c.circle(358, y, 5, colors[i]);
            c.text(372, y, label, 18, TEXT, 80);
            c.center(533, y, &format!("{:.2}°", angles[i]), 23, colors[i], 151);
            c.line(354, y + 33, 600, y + 33, 1, GRID);
        }
        c.center(410, 327, "温度", 16, DIM, 110);
        c.center(544, 327, "采样间隔", 16, DIM, 116);
        c.center(410, 357, &format!("{:.1} ℃", self.temp), 18, TEXT, 126);
        c.center(544, 357, &format!("{} ms", self.dt), 18, TEXT, 120);
        c.button(
            170,
            404,
            303,
            53,
            if self.camera {
                "切换到设备坐标"
            } else {
                "切换到镜头坐标"
            },
            true,
        );
        c.button(525, 411, 98, 46, "校准", false);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn sample(ms: u64, dps: Vec3) -> Sample {
        Sample {
            ms,
            acc: [0., 0., 1.],
            mag: ZERO,
            dps,
            temp: 29.,
        }
    }
    fn data(ms: u64) -> Event {
        Event::Data(
            "sample".into(),
            format!("{ms} 0 0 1 0.1 0.2 -0.05 0 0 0 31"),
        )
    }
    fn confirmed() -> Imu {
        let mut ui = Imu::new();
        ui.event(&data(10));
        ui.event(&Event::Tap(571, 430));
        assert_eq!(ui.mode, Mode::Confirm);
        ui.event(&Event::Tap(571, 430));
        assert_eq!(ui.mode, Mode::Confirm);
        ui.event(&data(500));
        ui.event(&Event::Tap(571, 430));
        assert_eq!(ui.mode, Mode::Collect);
        ui
    }
    #[test]
    fn stationary_and_axis_convention() {
        let s = sample(1, ZERO);
        let mut f = Attitude::start(&s).unwrap();
        for _ in 0..1000 {
            f.step(&s, 0.01)
        }
        for v in f.euler(false) {
            assert!(v.abs() < 1e-6)
        }
        assert!((f.euler(true)[0] + 90.).abs() < 1e-5);
        let tilted = Sample {
            acc: [0., 1., 1.],
            ..s
        };
        let f = Attitude::start(&tilted).unwrap();
        assert!((f.euler(false)[0] - 45.).abs() < 1e-6);
    }
    #[test]
    fn yaw_is_relative_until_magnetic_reference() {
        let s = sample(10, [0., 0., 90.]);
        let mut f = Attitude::start(&s).unwrap();
        for _ in 0..100 {
            f.step(&s, 0.01)
        }
        assert!((f.euler(false)[2] - 90.).abs() < 0.02);
        let north = Sample {
            mag: [1., 0., 0.],
            ..sample(1000, ZERO)
        };
        for _ in 0..600 {
            f.step(&north, 0.01)
        }
        assert!(f.euler(false)[2].abs() < 1.);
    }
    #[test]
    fn rejects_bad_frames_and_recovers() {
        let mut ui = Imu::new();
        for bad in [
            "unavailable",
            "x",
            "1 0 0 1 NaN 1 2 0 0 0 20",
            "2 1 1 2 3 4 5",
        ] {
            ui.sample(bad);
            assert!(ui.unavailable);
        }
        assert!(matches!(ui.event(&Event::Tap(500,43)),Action::Request(k,_) if k=="imu_open"));
        ui.event(&data(41));
        assert!(!ui.unavailable);
        assert!(ui.attitude.is_some());
        assert!(matches!(ui.event(&Event::Back), Action::Home));
    }
    #[test]
    fn turn_pause_unpause_and_cancel() {
        let mut ui = Imu::new();
        ui.event(&data(10));
        ui.event(&Event::Tap(320, 437));
        assert!(ui.camera);
        ui.event(&Event::Tap(530, 50));
        assert!(ui.paused);
        assert!(matches!(ui.event(&data(45)), Action::None));
        ui.event(&Event::Tap(530, 50));
        assert!(!ui.paused);
        let mut ui = confirmed();
        assert!(matches!(ui.event(&Event::Back), Action::Redraw));
        assert_eq!(ui.mode, Mode::Display);
        for ms in (550..18000).step_by(50) {
            assert!(!matches!(ui.event(&data(ms)), Action::Request(..)));
        }
    }
    #[test]
    fn calibration_saves_only_after_still_window() {
        let mut ui = confirmed();
        for ms in (550..16500).step_by(50) {
            assert!(!matches!(ui.event(&data(ms)), Action::Request(..)));
        }
        let Action::Request(k, v) = ui.event(&data(16_500)) else {
            panic!("missing calibration")
        };
        assert_eq!(k, "imu_bias");
        assert_eq!(v, "0.10000000 0.20000000 -0.05000000");
        assert_eq!(ui.mode, Mode::Saving);
        ui.event(&Event::Data(k, "ok".into()));
        assert_eq!(ui.mode, Mode::Success);
        assert!(ui.attitude.is_none());
    }
    #[test]
    fn moving_or_interrupted_never_writes() {
        let mut ui = confirmed();
        for ms in (550..6500).step_by(50) {
            ui.event(&data(ms));
        }
        let moved = Event::Data("sample".into(), "6500 0 0 1 23 0 0 0 0 0 30".into());
        assert!(!matches!(ui.event(&moved), Action::Request(..)));
        assert_eq!(ui.mode, Mode::Failed);
        let mut ui = confirmed();
        assert!(!matches!(ui.event(&data(99999)), Action::Request(..)));
        assert_eq!(ui.mode, Mode::Failed);
    }
}
