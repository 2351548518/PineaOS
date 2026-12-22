//! Read-only board telemetry. Never expose an unfiltered kernel uevent.
use std::{fs::File, io::Read};

fn read(path: &str) -> String {
    let mut out = String::new();
    if let Ok(f) = File::open(path) {
        if f.take(4096).read_to_string(&mut out).is_err() {
            out.clear();
        }
    }
    out
}
fn number(text: &str, max: i32) -> i32 {
    text.trim()
        .parse()
        .ok()
        .filter(|n| (0..=max).contains(n))
        .unwrap_or(-1)
}
pub fn battery(text: &str) -> (i32, bool) {
    let value = |name| text.lines().find_map(|l| l.strip_prefix(name));
    if value("POWER_SUPPLY_PRESENT=").unwrap_or("1") != "1" {
        return (-1, false);
    }
    let n = number(value("POWER_SUPPLY_CAPACITY=").unwrap_or(""), 100);
    (
        n,
        n >= 0 && value("POWER_SUPPLY_STATUS=") == Some("Charging"),
    )
}
pub fn snapshot() -> String {
    let (percent, charging) = battery(&read("/sys/class/power_supply/cw2015-battery/uevent"));
    let temp = number(&read("/sys/class/thermal/thermal_zone0/temp"), 150000);
    let khz = number(
        &read("/sys/devices/system/cpu/cpufreq/policy0/scaling_cur_freq"),
        5000000,
    );
    format!("P1 {percent} {} {temp} {khz}\n", charging as u8)
}

#[cfg(test)]
mod tests {
    #[test]
    fn accepts_zero_and_rejects_absent_or_invalid_gauge() {
        use super::battery;
        assert_eq!(
            battery("POWER_SUPPLY_CAPACITY=0\nPOWER_SUPPLY_STATUS=Charging"),
            (0, true)
        );
        assert_eq!(
            battery("POWER_SUPPLY_PRESENT=0\nPOWER_SUPPLY_CAPACITY=2"),
            (-1, false)
        );
        assert_eq!(battery("POWER_SUPPLY_CAPACITY=101"), (-1, false));
        assert_eq!(battery("POWER_SUPPLY_CAPACITY=100"), (100, false));
        assert_eq!(battery(""), (-1, false));
    }
}
