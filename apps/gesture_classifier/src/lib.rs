//! Local gesture classification. The SDK owns the camera and hand-landmark
//! network. Classification, confidence, class selection and UI live in Rust.
use pinea_sdk::*;
use pinea_sdk::vision::{Mode, Profile, Vision};
use std::fmt::Write;
use std::time::Instant;

const NAMES: [&str; 14] = [
    "数字一",
    "摊掌",
    "握拳",
    "OK",
    "比心",
    "比耶",
    "数字三",
    "数字四",
    "数字六",
    "我爱你",
    "手枪",
    "点赞",
    "数字九",
    "小指",
];
// Each row holds 40 scaled coefficients and a bias. Both modes share the
// same format whether exported locally or prepared by the on-board installer.
type Weights = [u8; 18 * 41 * 8];

#[cfg(feature = "local-weights")]
fn weights() -> Option<&'static Weights> {
    Some(include_bytes!("gesture.weights"))
}

#[cfg(not(feature = "local-weights"))]
fn decode_weights(data: &[u8]) -> Option<Weights> {
    let bytes: &Weights = data.try_into().ok()?;
    if !bytes
        .chunks_exact(8)
        .all(|v| f64::from_le_bytes(v.try_into().unwrap()).is_finite())
    {
        return None;
    }
    Some(*bytes)
}

#[cfg(not(feature = "local-weights"))]
fn weights() -> Option<&'static Weights> {
    use std::sync::OnceLock;
    static MODEL: OnceLock<Option<Weights>> = OnceLock::new();
    MODEL
        .get_or_init(|| {
            let path = "/var/lib/pineaos-installer/gesture.weights";
            let meta = std::fs::symlink_metadata(path).ok()?;
            if !meta.is_file() || meta.len() != std::mem::size_of::<Weights>() as u64 {
                return None;
            }
            decode_weights(&std::fs::read(path).ok()?)
        })
        .as_ref()
}

fn predict(
    points: &[i32],
    left: bool,
    width: i32,
    height: i32,
    simple: bool,
) -> Option<(usize, f64)> {
    let weights = weights()?;
    if points.len() < 71 || width <= 0 || height <= 0 {
        return None;
    }
    // Maix HandLandmarks starts with a rotated box of four XY pairs. Its
    // following 21 XYZ triples are in camera pixels, landmarks_rel=false.
    let joints = &points[8..71];
    let mut input = [0.0; 40];
    let sx = if left { 1.0 } else { -1.0 } / (width as f64);
    for (xy, xyz) in input.chunks_exact_mut(2).zip(joints[3..].chunks_exact(3)) {
        xy[0] = (xyz[0] as f64 - joints[0] as f64) * sx;
        xy[1] = (xyz[1] as f64 - joints[1] as f64) / height as f64;
    }
    let (offset, n) = if simple { (14, 4) } else { (0, 14) };
    let mut scores = [0.0; 14];
    let mut best = 0;
    let read = |i: usize| f64::from_le_bytes(weights[i * 8..i * 8 + 8].try_into().unwrap());
    for class in 0..n {
        let row = (offset + class) * 41;
        let mut score = read(row + 40);
        for (i, &x) in input.iter().enumerate() {
            score += x * read(row + i);
        }
        scores[class] = score;
        if score > scores[best] {
            best = class;
        }
    }
    // The vendor SVC uses softmax of its decision scores, not detector score.
    let den: f64 = scores[..n].iter().map(|&s| (s - scores[best]).exp()).sum();
    Some((best, 1.0 / den))
}

fn annotate(frame: &str, simple: bool) -> Option<(String, usize, u128)> {
    let mut rows = frame.lines();
    let header = rows.next()?;
    let mut fields = header.split_ascii_whitespace();
    let w = fields.next()?.parse::<i32>().ok()?;
    let h = fields.next()?.parse::<i32>().ok()?;
    fields.next()?.parse::<u32>().ok()?;
    if fields.next().is_some() || !(1..=4096).contains(&w) || !(1..=4096).contains(&h) {
        return None;
    }
    let mut output = String::with_capacity(frame.len() + 64);
    output.push_str(header);
    let mut count = 0;
    let mut elapsed = 0;
    for row in rows.take(48) {
        let Some((info, rest)) = row.split_once('|') else {
            continue;
        };
        let Some((points, _)) = rest.split_once('|') else {
            continue;
        };
        let left = match info.split_ascii_whitespace().nth(5) {
            Some("0") => true,
            Some("1") => false,
            _ => continue,
        };
        let mut raw = [0i32; 71];
        let mut fields = points.split_ascii_whitespace();
        if !raw.iter_mut().all(
            |p| match fields.next().and_then(|s| s.parse::<i32>().ok()) {
                Some(n) if n.unsigned_abs() <= 8192 => {
                    *p = n;
                    true
                }
                _ => false,
            },
        ) {
            continue;
        }
        let start = Instant::now();
        let Some((label, conf)) = predict(&raw, left, w, h, simple) else {
            continue;
        };
        elapsed += start.elapsed().as_nanos();
        count += 1;
        // Vision appends detection confidence itself. Keep the two scores
        // distinct, and leave all joint coordinates in camera space.
        let hand = if left { "左手" } else { "右手" };
        let _ = write!(
            output,
            "\n{info}|{points}|{hand} · {} #{label} {:.0}% · 检测",
            NAMES[label],
            conf * 100.0
        );
    }
    Some((output, count, elapsed))
}

struct Gesture {
    view: Vision,
    simple: bool,
    guide: bool,
    ready: bool,
    paused: bool,
    timing: Option<u128>,
}

impl Gesture {
    fn new() -> Self {
        Self {
            view: Vision::new(Profile {
                mode: Mode::Hands,
                title: "手势分类",
                model: "hand_landmarks",
                thresholds: [0.7, 0.45, 0.8],
                describe: None,
            }),
            simple: false,
            guide: false,
            ready: false,
            paused: false,
            timing: None,
        }
    }

    fn close_guide(&mut self, mode: Option<bool>) -> Action {
        self.guide = false;
        if let Some(simple) = mode {
            self.simple = simple;
            self.timing = None;
            // Selecting a new mode explicitly resumes live classification.
            if self.paused {
                self.paused = false;
                return self.view.event(&Event::Tap(525, 46));
            }
        }
        if self.paused {
            Action::Redraw
        } else {
            Action::Request("freeze".into(), "0".into())
        }
    }

    fn event(&mut self, event: &Event) -> Action {
        if weights().is_none() {
            return match event {
                Event::Back | Event::Tap(0..=84, 0..=80) => Action::Home,
                _ => Action::None,
            };
        }
        if let Event::Data(k, v) = event {
            if k == "vision" && v == "error" {
                self.ready = false;
                self.guide = false;
                self.paused = false;
                self.timing = None;
                return self.view.event(event);
            }
        }
        if self.guide {
            return match event {
                Event::Back | Event::Tap(0..=84, 0..=80) | Event::Tap(448..=624, 16..=80) => {
                    self.close_guide(None)
                }
                Event::Tap(20..=310, 383..=456) => self.close_guide(Some(true)),
                Event::Tap(330..=620, 383..=456) => self.close_guide(Some(false)),
                _ => Action::None,
            };
        }
        match event {
            Event::Tap(243..=428, 16..=80) if self.ready => {
                self.guide = true;
                if self.paused {
                    Action::Redraw
                } else {
                    Action::Request("freeze".into(), "1".into())
                }
            }
            Event::Data(key, data) if key == "frame" && !self.paused => {
                let Some((annotated, count, ns)) = annotate(data, self.simple) else {
                    return Action::None;
                };
                self.timing = ns.checked_div(count as u128);
                self.ready = true;
                self.view.event(&Event::Data("frame".into(), annotated))
            }
            _ => {
                let action = self.view.event(event);
                if let Action::Request(k, v) = &action {
                    if k == "freeze" {
                        self.paused = v == "1";
                    }
                }
                action
            }
        }
    }

    fn draw(&self, c: &mut Canvas) {
        if weights().is_none() {
            c.header("手势分类", "");
            c.text(42, 220, "手势模型不可用，请检查安装状态。", 19, TEXT, 556);
            return;
        }
        if self.guide {
            c.header("手势清单", "返回识别");
            c.card(20, 95, 600, 271);
            c.text(
                42,
                122,
                "精简模式识别前四类，完整模式识别全部手势。",
                17,
                DIM,
                556,
            );
            for (i, name) in NAMES.iter().enumerate() {
                let x = 42 + (i % 4) as i32 * 142;
                let y = 178 + (i / 4) as i32 * 49;
                c.text(
                    x,
                    y,
                    &format!("{i:02}  {name}"),
                    18,
                    if i < 4 { MINT } else { TEXT },
                    136,
                );
            }
            c.button(20, 383, 290, 73, "精简 · 4 类", self.simple);
            c.button(330, 383, 290, 73, "完整 · 14 类", !self.simple);
            return;
        }
        self.view.draw(c);
        if self.ready {
            c.button(
                243,
                19,
                185,
                57,
                if self.simple {
                    "手势 · 4 类"
                } else {
                    "手势 · 14 类"
                },
                false,
            );
            c.rect(40, 427, 320, 38, 8, BG);
            let text = if let Some(ns) = self.timing {
                format!("每只手分类  {:.1} μs", ns as f64 / 1000.0)
            } else {
                "请将整只手放入画面".to_string()
            };
            c.text(49, 446, &text, 16, DIM, 301);
        }
    }
}

pinea_sdk::application!(Gesture, "gesture_classifier", Gesture::new());

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(not(feature = "local-weights"))]
    #[test]
    fn runtime_model_requires_exact_finite_coefficients() {
        let mut values = [0; std::mem::size_of::<Weights>()];
        assert!(decode_weights(&values).is_some());
        assert!(decode_weights(&values[1..]).is_none());
        values[8..16].copy_from_slice(&f64::NAN.to_le_bytes());
        assert!(decode_weights(&values).is_none());
    }

    #[cfg(not(feature = "local-weights"))]
    #[test]
    fn missing_model_never_opens_camera() {
        let mut g = Gesture::new();
        assert_eq!(g.event(&Event::Tick(1)), Action::None);
        assert_eq!(g.event(&Event::Back), Action::Home);
        assert_eq!(predict(&[0; 71], false, 320, 224, false), None);
    }

    #[cfg(feature = "local-weights")]
    #[test]
    fn all_class_scores_match_offline_numpy_on_both_hands() {
        let mut counts = [0; 2];
        for line in include_str!("../tests/gesture-cases.txt").lines() {
            let mut fields = line.split_ascii_whitespace();
            let simple = fields.next() == Some("4");
            let expected = fields.next().unwrap().parse::<usize>().unwrap();
            let prob = fields.next().unwrap().parse::<f64>().unwrap();
            let relative = fields
                .map(|s| s.parse::<i32>().unwrap())
                .collect::<Vec<_>>();
            for left in [true, false] {
                let mut pts = vec![0; 8];
                pts.extend([160, 112, 20]);
                for xy in relative.chunks_exact(2) {
                    pts.extend([160 + if left { xy[0] } else { -xy[0] }, 112 + xy[1], -5]);
                }
                let (label, score) = predict(&pts, left, 320, 224, simple).unwrap();
                assert_eq!(label, expected);
                assert!((score - prob).abs() < 1e-9);
                let data = format!(
                    "320 224 15\n0 0 20 20 993 {} 0|{}|unused",
                    if left { 0 } else { 1 },
                    pts.iter()
                        .map(ToString::to_string)
                        .collect::<Vec<_>>()
                        .join(" ")
                );
                let (row, n, _) = annotate(&data, simple).unwrap();
                assert_eq!(n, 1);
                assert!(row.contains(NAMES[expected]));
            }
            counts[simple as usize] += 1;
        }
        assert_eq!(counts, [14, 4]);
    }

    #[test]
    fn incomplete_frames_never_classify() {
        assert!(predict(&[0; 70], false, 320, 224, false).is_none());
        assert!(annotate("0 0 4", true).is_none());
        assert_eq!(
            annotate("320 224 15\n0 0 20 20 993 0 0|1 2|left", false)
                .unwrap()
                .1,
            0
        );
    }

    #[cfg(feature = "local-weights")]
    #[test]
    fn selecting_modes_and_pausing_use_existing_camera_session() {
        let mut g = Gesture::new();
        assert_eq!(
            g.event(&Event::Tick(1)),
            Action::Request("model".into(), "hands hand_landmarks 0.7 0.45 0.8".into())
        );
        g.event(&Event::Data("frame".into(), "320 224 15".into()));
        let freeze = |value: &str| Action::Request("freeze".into(), value.into());
        assert_eq!(g.event(&Event::Tap(301, 42)), freeze("1"));
        assert_eq!(g.event(&Event::Tap(120, 412)), freeze("0"));
        assert!(g.simple);
        assert_eq!(g.event(&Event::Tap(501, 42)), freeze("1"));
        assert_eq!(g.event(&Event::Tap(301, 42)), Action::Redraw);
        assert_eq!(g.event(&Event::Back), Action::Redraw);
        assert!(g.paused);
        g.event(&Event::Tap(301, 42));
        assert_eq!(g.event(&Event::Tap(511, 412)), freeze("0"));
        assert!(!g.simple && !g.paused);
        assert_eq!(g.event(&Event::Back), Action::Home);
    }
}
