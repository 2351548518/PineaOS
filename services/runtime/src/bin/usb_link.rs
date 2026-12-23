//! Read-only, on-demand USB gadget observations. Run over a separate management
//! path. No sockets are opened, packet contents and device IDs are never read.
use std::fs;
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};

type Counters = [u64; 8];

fn network(text: &str, name: &str) -> Option<Counters> {
    let row = text.lines().find_map(|line| {
        let (label, fields) = line.split_once(':')?;
        (label.trim() == name).then_some(fields)
    })?;
    let values: Vec<_> = row.split_whitespace().collect();
    let mut out = [0; 8];
    // bytes, packets, errors and drops for RX then TX.
    for (dest, index) in out.iter_mut().zip([0, 1, 2, 3, 8, 9, 10, 11]) {
        *dest = values.get(index)?.parse().ok()?;
    }
    Some(out)
}

fn interrupts(text: &str) -> Option<u64> {
    let mut lines = text.lines();
    let cpus = lines
        .next()?
        .split_whitespace()
        .take_while(|s| s.starts_with("CPU"))
        .count();
    if cpus == 0 {
        return None;
    }
    let mut irqs = lines.filter_map(|line| {
        let (_, data) = line.split_once(':')?;
        let mut words = data.split_whitespace();
        if !matches!(words.clone().last(), Some("dwc3")) {
            return None;
        }
        let mut sum = 0u64;
        for _ in 0..cpus {
            sum = sum.checked_add(words.next()?.parse::<u64>().ok()?)?;
        }
        Some(sum)
    });
    let value = irqs.next()?;
    irqs.next().is_none().then_some(value)
}

fn register(dump: &str, name: &str) -> Option<u32> {
    let hex = dump.lines().find_map(|line| {
        let (k, v) = line.split_once('=')?;
        (k.trim() == name).then(|| v.trim())
    })?;
    u32::from_str_radix(hex.strip_prefix("0x")?, 16).ok()
}

fn text(path: impl AsRef<Path>) -> io::Result<String> {
    fs::read_to_string(path).map(|s| s.trim().to_owned())
}
fn needed<T>(v: Option<T>) -> io::Result<T> {
    v.ok_or_else(|| io::Error::other("incomplete or ambiguous USB counters"))
}

#[derive(Clone, Debug)]
struct Sample {
    net: [Counters; 2],
    irq: u64,
    carrier: [bool; 2],
    configured: bool,
    // Optional. Never enable debugfs or power up a suspended controller.
    dsts: Option<u32>,
    pending: Option<u32>,
    pm_ms: Option<u64>,
}

fn sample() -> io::Result<Sample> {
    let mut entries = fs::read_dir("/sys/class/udc")?;
    let udc = needed(entries.next())??;
    needed(entries.next().is_none().then_some(()))?;
    let node = udc.path();
    let pm = node.join("device/power");
    let dump = if text(pm.join("runtime_status")).as_deref().ok() == Some("active") {
        fs::read_to_string(
            PathBuf::from("/sys/kernel/debug")
                .join(udc.file_name())
                .join("regdump"),
        )
        .unwrap_or_default()
    } else {
        String::new()
    };
    let net = fs::read_to_string("/proc/net/dev")?;
    let carrier = |n| -> io::Result<bool> {
        match text(format!("/sys/class/net/usb{n}/carrier"))?.as_str() {
            "1" => Ok(true),
            "0" => Ok(false),
            _ => Err(io::Error::other("invalid carrier state")),
        }
    };
    Ok(Sample {
        net: [
            needed(network(&net, "usb0"))?,
            needed(network(&net, "usb1"))?,
        ],
        irq: needed(interrupts(&fs::read_to_string("/proc/interrupts")?))?,
        carrier: [carrier(0)?, carrier(1)?],
        configured: text(node.join("state"))? == "configured",
        dsts: register(&dump, "DSTS"),
        pending: register(&dump, "GEVNTCOUNT(0)").map(|v| v & 0xfffc),
        pm_ms: text(pm.join("runtime_suspended_time"))
            .ok()
            .and_then(|v| v.parse().ok()),
    })
}

fn classify(a: &Sample, b: &Sample, dual_probe_failed: bool) -> &'static str {
    if !a.configured || !b.configured {
        return "udc_not_configured";
    }
    if [a, b].iter().any(|s| s.carrier != [true, true]) {
        return "carrier_down";
    }
    if b.irq < a.irq
        || a.net
            .iter()
            .flatten()
            .zip(b.net.iter().flatten())
            .any(|(x, y)| y < x)
    {
        return "counters_reset";
    }
    if a.net
        .iter()
        .zip(&b.net)
        .any(|(x, y)| [2, 3, 6, 7].iter().any(|&i| x[i] != y[i]))
    {
        return "errors_or_drops";
    }
    let progress = |i: usize| a.net[i][1] != b.net[i][1] || a.net[i][5] != b.net[i][5];
    match (progress(0), progress(1)) {
        (true, true) => return "both_moved",
        (true, false) => return "only_usb0_moved",
        (false, true) => return "only_usb1_moved",
        _ => (),
    }
    if !dual_probe_failed {
        return "quiet";
    }
    if a.irq != b.irq || [a.pending, b.pending].into_iter().flatten().any(|v| v > 0) {
        return "controller_activity_no_packets";
    }
    let (Some(x), Some(y), Some(_), Some(_)) = (a.dsts, b.dsts, a.pending, b.pending) else {
        return "flat_missing_registers";
    };
    // AXera 4.19 DWC3 high-speed device: DEVCTRLHLT, USBLNKST[3:0],
    // CONNECTSPD[2:0] and SOFFN[13:0]. Two equal SOFs can reflect wraparound.
    if (x | y) & ((1 << 22) | (15 << 18) | 7) != 0 {
        return "check_link_state";
    }
    if (x ^ y) & (0x3fff << 3) == 0 {
        return "flat_same_frame_sample";
    }
    "dual_probe_failed_flat_irq_with_sof"
}

fn output(s: &Sample, state: &str) -> io::Result<()> {
    let opt = |n: Option<u64>| n.map(|v| v.to_string()).unwrap_or_else(|| "null".into());
    let mut out = io::stdout().lock();
    writeln!(
        out,
        concat!(
            "{{\"state\":\"{}\",\"irq\":{},\"configured\":{},\"carrier\":{:?},",
            "\"usb0\":{:?},\"usb1\":{:?},\"dsts\":{},\"pending\":{},\"pm_ms\":{}}}"
        ),
        state,
        s.irq,
        s.configured,
        s.carrier,
        s.net[0],
        s.net[1],
        opt(s.dsts.map(u64::from)),
        opt(s.pending.map(u64::from)),
        opt(s.pm_ms)
    )?;
    out.flush()
}

fn main() -> io::Result<()> {
    let mut prev = sample()?;
    output(&prev, "baseline")?;
    // One command byte per comparison. Normal input or whitespace never
    // asserts that either host interface initiated a transfer.
    for byte in io::stdin().lock().bytes() {
        let v = byte?;
        match v {
            b'.' | b'!' => {
                let next = sample()?;
                output(&next, classify(&prev, &next, v == b'!'))?;
                prev = next;
            }
            b'\n' | b'\r' => (),
            _ => return Err(io::Error::other("expected . or !")),
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    fn idle() -> Sample {
        Sample {
            net: [[1; 8]; 2],
            irq: 7,
            configured: true,
            carrier: [true; 2],
            dsts: Some(0x20008),
            pending: Some(0),
            pm_ms: None,
        }
    }

    #[test]
    fn counters_are_exact_and_cpu_count_is_dynamic() {
        let rows = " usb01: 5 3\nusb0: 10 3 1 0 99 98 97 96 20 4 2 1";
        assert_eq!(network(rows, "usb0"), Some([10, 3, 1, 0, 20, 4, 2, 1]));
        assert_eq!(network(rows, "usb1"), None);
        assert_eq!(network(rows, "usb01"), None);
        assert_eq!(
            interrupts("CPU0 CPU1 CPU2\n67: 1 2 4 GIC 0 Level dwc3"),
            Some(7)
        );
        assert_eq!(interrupts("CPU0\n4: 1 dwc3\n5: 2 dwc3"), None);
        assert_eq!(
            register("DSTS = 0x00020a18\nDCTL = 0xff", "DSTS"),
            Some(0x20a18)
        );
    }

    #[test]
    fn no_conclusion_from_an_idle_bus() {
        let a = idle();
        let mut b = a.clone();
        assert_eq!(classify(&a, &b, true), "flat_same_frame_sample");
        b.dsts = Some(0x20048);
        assert_eq!(classify(&a, &b, false), "quiet");
        assert_eq!(
            classify(&a, &b, true),
            "dual_probe_failed_flat_irq_with_sof"
        );
        b.pending = None;
        assert_eq!(classify(&a, &b, true), "flat_missing_registers");
        b.pending = Some(4);
        assert_eq!(classify(&a, &b, true), "controller_activity_no_packets");
        b.pending = Some(0);
        b.irq += 1;
        assert_eq!(classify(&a, &b, true), "controller_activity_no_packets");
    }

    #[test]
    fn resets_and_drops_take_priority() {
        let a = idle();
        let mut b = a.clone();
        b.net[1][1] += 1;
        assert_eq!(classify(&a, &b, true), "only_usb1_moved");
        b.net[0][5] += 1;
        assert_eq!(classify(&a, &b, true), "both_moved");
        b.net[1][7] += 1;
        assert_eq!(classify(&a, &b, true), "errors_or_drops");
        b.irq = 0;
        assert_eq!(classify(&a, &b, true), "counters_reset");
        b.carrier[0] = false;
        assert_eq!(classify(&a, &b, true), "carrier_down");
        b.configured = false;
        assert_eq!(classify(&a, &b, true), "udc_not_configured");
    }
}
