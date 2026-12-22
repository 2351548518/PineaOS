//! Wi-Fi association and the route to MAP are independent. Only the native
//! network page uses the local observer. Never resolve or connect on this thread.
use crate::{AMBER, DIM, MINT};
use std::collections::BTreeMap;
use std::net::Ipv4Addr;
use std::time::{Instant, SystemTime, UNIX_EPOCH};

type Fields = BTreeMap<String, String>;
type Label = (&'static str, &'static str);

#[derive(Clone, Copy, Debug, Default, Eq, PartialEq)]
enum State {
    #[default]
    Unknown,
    Checking,
    Wifi,
    Ethernet,
    NoWifi,
    NoIp,
    NoRoute,
    Gateway,
    Dns,
    Tcp,
    Tls,
    Timeout,
    Service,
}

fn address(value: &str) -> Option<Ipv4Addr> {
    value
        .parse::<Ipv4Addr>()
        .ok()
        .filter(|ip| !ip.is_unspecified() && !ip.is_link_local())
}

const RENEW: u64 = 75;
const TTL: u64 = 90;
const WAIT: u64 = 12;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
struct Sample {
    updated: u64,
    generation: Option<u64>,
    state: State,
}

fn decode(raw: &str, now: u64, fields: &Fields) -> Option<Sample> {
    let (mut state, mut updated, mut iface, mut ip, mut gateway) = (None, None, None, None, None);
    let mut generation = None;
    for line in raw.lines() {
        let (key, value) = line.split_once('=')?;
        let slot = match key {
            "state" => &mut state,
            "updated" => &mut updated,
            "iface" => &mut iface,
            "ip" => &mut ip,
            "gateway" => &mut gateway,
            "generation" => &mut generation,
            _ => continue,
        };
        if slot.replace(value).is_some() {
            return None;
        }
    }
    let updated = updated?.parse::<u64>().ok()?;
    let generation = generation.map(str::parse::<u64>).transpose().ok()?;
    if now.checked_sub(updated)? > TTL {
        return None;
    }
    let field = |k: &str| fields.get(k).map_or("", String::as_str);
    let state = match state? {
        "checking" => State::Checking,
        "no_wifi" if field("wlan0") == "未连接" => State::NoWifi,
        "no_ip" if address(field("wlan0")).is_none() => State::NoIp,
        "no_route" if address(field("gateway")).is_none() => State::NoRoute,
        status => {
            // A result belonging to the previous access point must not be
            // displayed after roaming, address renewal or loss of carrier.
            let dev = iface?;
            if address(field(dev))? != address(ip?)? {
                return None;
            }
            let online = match dev {
                "wlan0" if address(field("gateway"))? == address(gateway?)? => State::Wifi,
                "eth0" => State::Ethernet,
                _ => return None,
            };
            match status {
                "online" => online,
                "gateway" => State::Gateway,
                "dns" => State::Dns,
                "tcp" => State::Tcp,
                "tls" => State::Tls,
                "timeout" => State::Timeout,
                "service" => State::Service,
                _ => return None,
            }
        }
    };
    Some(Sample {
        updated,
        generation,
        state,
    })
}

#[cfg(all(target_os = "linux", not(test)))]
fn ask() -> bool {
    use std::os::unix::net::UnixDatagram;
    UnixDatagram::unbound()
        .and_then(|s| {
            s.set_nonblocking(true)?;
            s.send_to(b"check", "/run/pinea-network/check.sock")
        })
        .ok()
        == Some(5)
}
#[cfg(not(all(target_os = "linux", not(test))))]
fn ask() -> bool {
    false
}

#[derive(Default)]
pub(super) struct Probe {
    last_request: Option<Instant>,
    before: Option<Sample>,
    waiting: bool,
    state: State,
}

impl Probe {
    pub(super) fn pending(&self) -> bool {
        self.waiting
    }

    pub(super) fn reset(&mut self) -> bool {
        let changed = self.state != State::Unknown;
        *self = Self::default();
        changed
    }

    pub(super) fn update(&mut self, fields: &Fields) -> bool {
        // Read BEFORE sending. The monitor publishes atomically, and a fast
        // response can arrive in the same wall-clock second as the old one.
        let sample = if cfg!(test) {
            None
        } else {
            crate::network_watch::contents(std::path::Path::new("/run/pinea-network/status"), 1024)
        };
        let now = SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap_or_default()
            .as_secs();
        self.poll(
            sample.as_deref().unwrap_or(""),
            now,
            fields,
            Instant::now(),
            ask,
        )
    }

    fn poll(
        &mut self,
        raw: &str,
        now: u64,
        fields: &Fields,
        tick: Instant,
        ask: impl FnOnce() -> bool,
    ) -> bool {
        let sample = decode(raw, now, fields);
        let age = |stamp: Instant| tick.saturating_duration_since(stamp).as_secs();
        // The service deliberately has no stable-state timer. Refresh only
        // while this page is foreground, with a route, and nobody else has
        // just probed. No timer, thread or descriptor survives page exit.
        let has = |name: &str| fields.get(name).and_then(|v| address(v)).is_some();
        let renew = self.last_request.is_some_and(|t| age(t) >= RENEW)
            && sample.is_none_or(|s| now - s.updated >= RENEW)
            && (has("eth0") || (has("wlan0") && has("gateway")));
        if self.last_request.is_none() || renew {
            self.before = sample;
            self.last_request = Some(tick);
            self.waiting = ask();
        }
        if self.last_request.is_some_and(|t| age(t) >= WAIT) {
            self.waiting = false;
        }
        let fresh = sample.filter(|s| {
            self.before
                .is_none_or(|old| match (s.generation, old.generation) {
                    (Some(a), Some(b)) => a > b,
                    _ => s.updated > old.updated, // previous monitor without a generation
                })
        });
        let next = match fresh {
            Some(s) if s.state != State::Checking => {
                self.waiting = false;
                self.before = None;
                s.state
            }
            Some(s) if now - s.updated < WAIT => State::Checking,
            _ if self.waiting => State::Checking,
            _ => State::Unknown,
        };
        let previous = std::mem::replace(&mut self.state, next);
        previous != next
    }

    pub(super) fn labels(&self, wlan: &str, gateway: &str) -> (Label, Label) {
        let local = match wlan {
            "未连接" => ("Wi-Fi 未连接", DIM),
            _ if address(wlan).is_none() => ("Wi-Fi 无可用地址", AMBER),
            _ if address(gateway).is_none() => ("Wi-Fi 无网关", AMBER),
            _ => ("Wi-Fi 已连接", MINT),
        };
        let remote = match self.state {
            State::Unknown => ("MAP 状态未知，请重新检测", DIM),
            State::Checking => ("正在检测 MAP 连接…", DIM),
            State::Wifi => ("MAP 可达 · 通过 Wi-Fi", MINT),
            State::Ethernet => ("MAP 可达 · 通过以太网", MINT),
            State::NoWifi => ("MAP 不可达，请连接网络", AMBER),
            State::NoIp => ("MAP 不可达，等待分配地址", AMBER),
            State::NoRoute => ("MAP 不可达，缺少默认路由", AMBER),
            State::Gateway => ("MAP 不可达，网关无响应，请重连", AMBER),
            State::Dns => ("MAP 域名解析失败，请检查 DNS", AMBER),
            State::Tcp => ("MAP 连接失败，请检查外网", AMBER),
            State::Tls => ("MAP 证书或握手异常，请核对时间", AMBER),
            State::Timeout => ("MAP 连接超时，请检查网络", AMBER),
            State::Service => ("MAP 服务异常，请稍后重试", AMBER),
        };
        (local, remote)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::Duration;
    fn legacy(raw: &str, now: u64, fields: &Fields) -> Option<(u64, State)> {
        decode(raw, now, fields).map(|s| (s.updated, s.state))
    }
    fn run(probe: &mut Probe, raw: &str, now: u64, fields: &Fields) -> bool {
        probe.poll(raw, now, fields, Instant::now(), || {
            panic!("unexpected new check")
        })
    }
    fn station() -> Fields {
        Fields::from([
            ("wlan0".into(), "192.0.2.40".into()),
            ("gateway".into(), "192.0.2.1".into()),
        ])
    }
    const ONLINE: &str =
        "updated=1000\niface=wlan0\nip=192.0.2.40\ngateway=192.0.2.1\nstate=online\n";

    #[test]
    fn strong_signal_never_implies_service_connectivity() {
        let mut probe = Probe {
            last_request: Some(Instant::now()),
            ..Probe::default()
        };
        let mut fields = station();
        fields.insert("signal".into(), "-39 dBm".into());
        for state in ["gateway", "dns", "tcp", "tls", "timeout", "service"] {
            let raw = ONLINE.replace("online", state);
            assert!(run(&mut probe, &raw, 1000, &fields));
            assert!(!run(&mut probe, &raw, 1001, &fields));
            let ((_, link), (msg, map)) = probe.labels("192.0.2.40", "192.0.2.1");
            assert_eq!((link, map), (MINT, AMBER));
            assert!(msg.starts_with("MAP"));
        }
        assert!(run(&mut probe, ONLINE, 1002, &fields));
        assert_eq!(probe.state, State::Wifi);
    }

    #[test]
    fn reject_old_network_stale_future_and_ambiguous_samples() {
        let mut fields = station();
        assert_eq!(legacy(ONLINE, 1090, &fields), Some((1000, State::Wifi)));
        assert_eq!(decode(ONLINE, 1091, &fields), None);
        assert_eq!(decode(ONLINE, 999, &fields), None);
        for bad in [
            "",
            "state=online",
            &(ONLINE.to_owned() + "state=tcp"),
            &ONLINE.replace("192.0.2.1", "192.0.2.2"),
            &ONLINE.replace("wlan0", "usb0"),
        ] {
            assert_eq!(decode(bad, 1000, &fields), None);
        }
        for ip in ["未连接", "—", "192.0.2.41"] {
            fields.insert("wlan0".into(), ip.into());
            assert_eq!(decode(ONLINE, 1000, &fields), None);
        }
        fields.insert("eth0".into(), "192.0.2.40".into());
        assert_eq!(
            legacy(&ONLINE.replace("wlan0", "eth0"), 1000, &fields),
            Some((1000, State::Ethernet))
        );
    }

    #[test]
    fn link_loss_and_missing_addresses_override_old_success() {
        let mut fields = station();
        fields.remove("gateway");
        assert_eq!(decode(ONLINE, 1000, &fields), None);
        for (wlan, word, state) in [
            ("192.0.2.40", "no_route", State::NoRoute),
            ("—", "no_ip", State::NoIp),
            ("未连接", "no_wifi", State::NoWifi),
        ] {
            fields.insert("wlan0".into(), wlan.into());
            assert_eq!(
                legacy(&format!("updated=1000\nstate={word}"), 1000, &fields),
                Some((1000, state))
            );
            assert_eq!(decode(ONLINE, 1000, &fields), None);
        }
    }

    #[test]
    fn refresh_waits_for_new_evidence_then_expires() {
        let mut probe = Probe::default();
        let fields = station();
        let t = Instant::now();
        assert!(probe.poll(ONLINE, 1002, &fields, t, || true));
        assert_eq!(probe.state, State::Checking);
        assert!(probe.poll(
            ONLINE,
            1014,
            &fields,
            t + Duration::from_secs(WAIT),
            || unreachable!()
        ));
        assert!(!probe.pending());
        assert_eq!(probe.state, State::Unknown);
        assert!(run(
            &mut probe,
            &ONLINE.replace("1000", "1014"),
            1014,
            &fields
        ));
        assert_eq!(probe.state, State::Wifi);
        assert!(!probe.pending());
        assert!(run(&mut probe, "", 1015, &fields));
        assert_eq!(probe.state, State::Unknown);
    }

    #[test]
    fn same_second_manual_refresh_must_see_a_new_publication() {
        let fields = station();
        let prior = format!("generation=123\n{ONLINE}");
        for sent in [true, false] {
            let mut p = Probe::default();
            p.poll(&prior, 1000, &fields, Instant::now(), || sent);
            for raw in [&prior, &prior.replace("123", "122")] {
                assert!(!run(&mut p, raw, 1000, &fields));
                assert_eq!(
                    p.state,
                    if sent {
                        State::Checking
                    } else {
                        State::Unknown
                    }
                );
            }
            let after = prior.replace("123", "124").replace("online", "dns");
            assert!(run(&mut p, &after, 1000, &fields));
            assert!(matches!(p.state, State::Dns) && !p.pending());
        }
        assert!(decode(&format!("generation=invalid\n{ONLINE}"), 1000, &fields).is_none());
        assert!(decode(&format!("generation=999\n{prior}"), 1000, &fields).is_none());
    }

    #[test]
    fn visible_page_renews_before_expiry_unless_another_client_just_checked() {
        let t = Instant::now();
        let mut p = Probe::default();
        let mut fields = station();
        let mut requests = 0;
        for elapsed in 0..=155 {
            let updated = match elapsed {
                0 => 1000,
                1..=72 => 1001,
                73..=148 => 1073,
                _ => 1149,
            };
            let report = ONLINE.replace("1000", &updated.to_string());
            p.poll(
                &report,
                1000 + elapsed,
                &fields,
                t + Duration::from_secs(elapsed),
                || {
                    requests += 1;
                    true
                },
            );
            assert_eq!(requests, if elapsed < 148 { 1 } else { 2 });
            assert_eq!(
                p.state,
                if matches!(elapsed, 0 | 148) {
                    State::Checking
                } else {
                    State::Wifi
                }
            );
        }
        fields.remove("gateway");
        p.poll(
            "",
            1230,
            &fields,
            t + Duration::from_secs(230),
            || unreachable!(),
        );
        assert_eq!(p.state, State::Unknown);
    }
}
