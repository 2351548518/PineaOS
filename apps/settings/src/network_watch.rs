//! Read-only snapshot for the network tile. Do not reuse it for authorization:
//! changing a connection still requires a fresh check of the supplicant profile,
//! the SSH transport, the device mode and the current user confirmation.
use std::fmt::Write;
use std::fs::File;
use std::io::{self, Read};
use std::net::Ipv4Addr;
use std::path::Path;

type Addresses = [Option<Ipv4Addr>; 4];

// Use an unbound, nonblocking socket as an ioctl descriptor only. No scan,
// connection, packet, name resolution, subprocess or MaixPy import is needed.
#[cfg(all(target_os = "linux", target_pointer_width = "64"))]
fn addresses() -> io::Result<Addresses> {
    use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
    use std::os::raw::{c_int, c_ulong};
    extern "C" {
        fn socket(domain: c_int, kind: c_int, protocol: c_int) -> c_int;
        fn ioctl(fd: c_int, op: c_ulong, ...) -> c_int;
    }
    const AF_INET: c_int = 2;
    const SOCK_DGRAM: c_int = 2;
    const NONBLOCK_CLOEXEC: c_int = 0x800 | 0x80000;
    const SIOCGIFADDR: c_ulong = 0x8915;
    // Linux LP64 ifreq: IFNAMSIZ bytes followed by the 24-byte ifr_ifru
    // union. SIOCGIFADDR returns sockaddr_in in its first 16 bytes.
    #[repr(C, align(8))]
    struct Ifreq {
        name: [u8; 16],
        addr: [u8; 24],
    }

    // SAFETY: the socket is neither bound nor shared. OwnedFd closes the
    // descriptor on every exit including errors.
    let raw = unsafe { socket(AF_INET, SOCK_DGRAM | NONBLOCK_CLOEXEC, 0) };
    if raw < 0 {
        return Err(io::Error::last_os_error());
    }
    let socket = unsafe { OwnedFd::from_raw_fd(raw) };
    let net = Path::new("/sys/class/net");
    if !net.is_dir() {
        return Err(io::ErrorKind::NotFound.into());
    }
    collect(|name| {
        if !net.join(name).try_exists()? {
            return Ok(None);
        }
        let mut req = Ifreq {
            name: [0; 16],
            addr: [0; 24],
        };
        req.name[..name.len()].copy_from_slice(name.as_bytes());
        // SAFETY: the interface names below are all shorter than IFNAMSIZ,
        // and the writable, aligned ifreq lives until the call returns.
        if unsafe { ioctl(socket.as_raw_fd(), SIOCGIFADDR, &mut req as *mut Ifreq) } < 0 {
            let error = io::Error::last_os_error();
            return match error.raw_os_error() {
                // ENODEV during hot unplug or EADDRNOTAVAIL before DHCP.
                Some(19 | 99) => Ok(None),
                _ => Err(error),
            };
        }
        if u16::from_ne_bytes([req.addr[0], req.addr[1]]) != AF_INET as u16 {
            return Ok(None);
        }
        let ip = Ipv4Addr::new(req.addr[4], req.addr[5], req.addr[6], req.addr[7]);
        Ok((!ip.is_unspecified()).then_some(ip))
    })
}

#[cfg(not(all(target_os = "linux", target_pointer_width = "64")))]
fn addresses() -> io::Result<Addresses> {
    Err(io::ErrorKind::Unsupported.into())
}

fn collect(mut read: impl FnMut(&str) -> io::Result<Option<Ipv4Addr>>) -> io::Result<Addresses> {
    Ok([
        read("wlan0")?,
        read("eth0")?,
        match read("usb0")? {
            Some(v) => Some(v),
            None => read("rndis0")?,
        },
        match read("usb1")? {
            Some(v) => Some(v),
            None => read("ncm0")?,
        },
    ])
}

pub(crate) fn contents(path: &Path, limit: u64) -> Option<String> {
    let mut data = String::new();
    File::open(path)
        .ok()?
        .take(limit + 1)
        .read_to_string(&mut data)
        .ok()?;
    (data.len() <= limit as usize).then_some(data)
}

fn disconnected(carrier: Option<&str>, state: Option<&str>, ap: bool) -> bool {
    !ap && (carrier.map(str::trim) == Some("0") || state.map(str::trim) == Some("down"))
}

fn strength(table: &str) -> Option<i32> {
    for row in table.lines() {
        let mut fields = row.split_ascii_whitespace();
        if fields.next() != Some("wlan0:") {
            continue;
        }
        let dbm = fields.nth(2)?.parse::<f32>().ok()?;
        let level = dbm as i32;
        return (-127..0).contains(&level).then_some(level);
    }
    None
}

fn gateway(table: &str) -> Option<Ipv4Addr> {
    for row in table.lines() {
        let mut fields = row.split_ascii_whitespace();
        if fields.next() != Some("wlan0") || fields.next() != Some("00000000") {
            continue;
        }
        let address = fields.next()?;
        let flags = u32::from_str_radix(fields.next()?, 16).ok()?;
        if flags & 3 == 3 && address.len() == 8 {
            let raw = u32::from_str_radix(address, 16).ok()?;
            return Some(Ipv4Addr::from(raw.to_le_bytes()));
        }
    }
    None
}

fn encode(ips: Addresses, down: bool, signal: Option<i32>, route: Option<Ipv4Addr>) -> String {
    let mut text = String::with_capacity(128);
    for (i, key) in ["wlan0=", "|eth0=", "|usb0=", "|usb1="].iter().enumerate() {
        text.push_str(key);
        match ips[i] {
            _ if i == 0 && down => text.push_str("未连接"),
            Some(ip) => {
                let _ = write!(text, "{ip}");
            }
            None => text.push('—'),
        }
    }
    if !down {
        if let Some(n) = signal {
            let _ = write!(text, "|signal={n} dBm");
        }
        if let Some(ip) = route {
            let _ = write!(text, "|gateway={ip}");
        }
    }
    text
}

fn sample() -> Option<String> {
    let ips = addresses().ok()?;
    // Match lexists() even for a dangling AP marker. A stale lease may
    // otherwise be displayed after the peer hotspot was switched off.
    let ap = Path::new("/boot/wifi.ap").symlink_metadata().is_ok();
    let wlan = Path::new("/sys/class/net/wlan0");
    let down = disconnected(
        contents(&wlan.join("carrier"), 16).as_deref(),
        contents(&wlan.join("operstate"), 16).as_deref(),
        ap,
    );
    if down {
        return Some(encode(ips, true, None, None));
    }
    let signal = contents(Path::new("/proc/net/wireless"), 16384)
        .as_deref()
        .and_then(strength);
    let route = contents(Path::new("/proc/net/route"), 65536)
        .as_deref()
        .and_then(gateway);
    Some(encode(ips, false, signal, route))
}

/// Return the byte length of the UTF-8 settings payload, without NUL.
/// A zero return leaves the buffer unchanged and requests the SDK fallback.
///
/// # Safety
/// For non-null output the caller supplies at least len writable bytes.
#[no_mangle]
pub unsafe extern "C" fn pd_settings_network(out: *mut u8, len: usize) -> usize {
    if out.is_null() || len < 32 {
        return 0;
    }
    let Ok(Some(text)) = std::panic::catch_unwind(sample) else {
        return 0;
    };
    if text.len() > len {
        return 0;
    }
    unsafe {
        std::ptr::copy_nonoverlapping(text.as_ptr(), out, text.len());
    }
    text.len()
}

// A route notification is only a hint to read the public interface fields
// again. We never decode, retain or forward the notification payload.
#[cfg(target_os = "linux")]
mod route {
    use std::io;
    use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};
    use std::os::raw::{c_int, c_void};

    pub(super) type Source = OwnedFd;
    #[repr(C)]
    #[derive(Default)]
    struct Address {
        family: u16,
        pad: u16,
        port: u32,
        groups: u32,
    }

    extern "C" {
        fn socket(domain: c_int, kind: c_int, protocol: c_int) -> c_int;
        fn bind(fd: c_int, addr: *const Address, len: u32) -> c_int;
        fn recvfrom(
            fd: c_int,
            buf: *mut c_void,
            len: usize,
            flags: c_int,
            addr: *mut Address,
            addr_len: *mut u32,
        ) -> isize;
    }
    const AF_NETLINK: u16 = 16;
    const SOCK_DGRAM: c_int = 2;
    const NONBLOCK_CLOEXEC: c_int = 0x800 | 0x80000;
    const NETLINK_ROUTE: c_int = 0;
    const GROUPS: u32 = 1 | 0x10 | 0x40; // LINK, IPV4_IFADDR, IPV4_ROUTE
    const LEN: u32 = std::mem::size_of::<Address>() as u32;

    pub(super) fn subscribe() -> Option<Source> {
        // SAFETY: the kernel assigns the port. No address or descriptor is
        // shared, including with children after an exec.
        let raw = unsafe {
            socket(
                AF_NETLINK as c_int,
                SOCK_DGRAM | NONBLOCK_CLOEXEC,
                NETLINK_ROUTE,
            )
        };
        if raw < 0 {
            return None;
        }
        let fd = unsafe { OwnedFd::from_raw_fd(raw) };
        let addr = Address {
            family: AF_NETLINK,
            groups: GROUPS,
            ..Address::default()
        };
        if unsafe { bind(fd.as_raw_fd(), &addr, LEN) } != 0 {
            return None;
        }
        Some(fd)
    }

    pub(super) fn drain(fd: &Source) -> io::Result<bool> {
        let mut changed = false;
        // Bounded work even when DHCP and several interfaces change together.
        for _ in 0..32 {
            let mut source = Address::default();
            let mut len = LEN;
            let mut byte = 0u8;
            // SAFETY: one writable byte suffices to discard a whole datagram,
            // and the source address has exactly the advertised capacity.
            let n = unsafe {
                recvfrom(
                    fd.as_raw_fd(),
                    (&mut byte as *mut u8).cast(),
                    1,
                    0,
                    &mut source,
                    &mut len,
                )
            };
            if n < 0 {
                let error = io::Error::last_os_error();
                match error.kind() {
                    io::ErrorKind::WouldBlock => break,
                    io::ErrorKind::Interrupted => continue,
                    _ if error.raw_os_error() == Some(105) => return Ok(true), // ENOBUFS
                    _ => return Err(error),
                }
            }
            if n > 0 && len == LEN && source.family == AF_NETLINK && source.port == 0 {
                changed = true;
            }
        }
        Ok(changed)
    }
}

#[cfg(not(target_os = "linux"))]
mod route {
    pub(super) type Source = ();
    pub(super) fn subscribe() -> Option<Source> {
        None
    }
    pub(super) fn drain(_: &Source) -> std::io::Result<bool> {
        Ok(false)
    }
}

/// Only a successful native snapshot opts the page in. A failed subscription
/// or receive keeps the existing five-second timer and costs no more syscalls.
pub(super) struct Watch {
    source: Option<route::Source>,
    next: u64,
}

impl Watch {
    pub(super) fn open() -> Self {
        Self {
            source: if cfg!(test) { None } else { route::subscribe() },
            next: 0,
        }
    }
    pub(super) fn changed(&mut self, now: u64) -> bool {
        poll(&mut self.source, &mut self.next, now, route::drain)
    }
}

fn poll<T>(
    source: &mut Option<T>,
    next: &mut u64,
    now: u64,
    drain: impl FnOnce(&T) -> io::Result<bool>,
) -> bool {
    if now < *next {
        return false;
    }
    let Some(fd) = source.as_ref() else {
        return false;
    };
    *next = now.saturating_add(150);
    match drain(fd) {
        Ok(changed) => changed,
        Err(_) => {
            *source = None;
            false
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn ip(n: u8) -> Option<Ipv4Addr> {
        Some(Ipv4Addr::new(192, 0, 2, n))
    }

    #[test]
    fn aliases_and_dhcp_loss_only_mask_wifi() {
        let ips = collect(|name| {
            Ok(match name {
                "wlan0" => ip(8),
                "eth0" => ip(9),
                "rndis0" => ip(10),
                "ncm0" => ip(11),
                _ => None,
            })
        })
        .unwrap();
        assert_eq!(encode(ips, false, Some(-57), ip(1)),
            "wlan0=192.0.2.8|eth0=192.0.2.9|usb0=192.0.2.10|usb1=192.0.2.11|signal=-57 dBm|gateway=192.0.2.1");
        assert_eq!(
            encode(ips, true, Some(-57), ip(1)),
            "wlan0=未连接|eth0=192.0.2.9|usb0=192.0.2.10|usb1=192.0.2.11"
        );
    }
    #[test]
    fn native_usb_interfaces_win_and_unknown_is_not_disconnected() {
        let ips = collect(|name| {
            Ok(match name {
                "rndis0" | "ncm0" => panic!("alias should not be queried"),
                "usb0" => ip(10),
                "usb1" => ip(11),
                _ => None,
            })
        })
        .unwrap();
        assert_eq!(
            encode(ips, false, None, None),
            "wlan0=—|eth0=—|usb0=192.0.2.10|usb1=192.0.2.11"
        );
        assert!(collect(|_| Err(io::ErrorKind::PermissionDenied.into())).is_err());
        assert!(!disconnected(None, None, false));
        assert!(!disconnected(Some("0?"), Some("unknown"), false));
        assert!(disconnected(Some("0\n"), Some("up"), false));
        assert!(disconnected(None, Some("down\n"), false));
        assert!(!disconnected(Some("0\n"), Some("down"), true));
    }
    #[test]
    fn wireless_signal_and_default_route_only() {
        assert_eq!(
            strength("usb0: 0 0 -70.\nwlan0: 0000 55. -57. -256\n"),
            Some(-57)
        );
        for dbm in ["0", "25", "-128", "NaN", "n/a"] {
            assert_eq!(strength(&format!("wlan0: x x {dbm}")), None);
        }
        let rows="usb0 00000000 00000001 0003\nwlan0 00000000 00000000 0001\nwlan0 00000000 010200C0 0003 0\n";
        assert_eq!(gateway(rows), ip(1));
        assert_eq!(gateway("wlan0 00000000 010200C0 0002"), None);
        assert_eq!(gateway("wlan0 00000000 nonhex!! 0003"), None);
    }
    #[test]
    fn abi_rejects_invalid_output_before_reading_system_state() {
        let mut tiny = [7u8; 4];
        assert_eq!(
            unsafe { pd_settings_network(tiny.as_mut_ptr(), tiny.len()) },
            0
        );
        assert_eq!(unsafe { pd_settings_network(std::ptr::null_mut(), 256) }, 0);
        assert_eq!(tiny, [7; 4]);
    }

    #[test]
    fn burst_notifications_are_coalesced_without_per_tick_syscalls() {
        let mut source = Some(());
        let mut next = 0;
        assert!(poll(&mut source, &mut next, 500, |_| Ok(true)));
        for n in 501..650 {
            assert!(!poll(&mut source, &mut next, n, |_| panic!(
                "redundant read"
            )));
        }
        assert!(poll(&mut source, &mut next, 650, |_| Ok(true)));
        assert!(!poll(&mut source, &mut next, 800, |_| Ok(false)));
    }

    #[test]
    fn failed_receive_closes_source_once_and_does_not_retry_each_tick() {
        use std::cell::Cell;
        struct Guard<'a>(&'a Cell<u32>);
        impl Drop for Guard<'_> {
            fn drop(&mut self) {
                self.0.set(self.0.get() + 1);
            }
        }
        let closed = Cell::new(0);
        let mut source = Some(Guard(&closed));
        let mut next = 0;
        assert!(!poll(&mut source, &mut next, 0, |_| Err(
            io::ErrorKind::NotConnected.into()
        )));
        assert!(source.is_none());
        assert_eq!(closed.get(), 1);
        assert!(!poll(&mut source, &mut next, 5000, |_| panic!(
            "closed source"
        )));
    }
}
