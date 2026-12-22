//! One foreground ISP owner and one cooperative inference slot.
pub fn engines(names: &[u8]) -> Option<u8> {
    match names {
        b"camera" => Some(1),
        b"npu" => Some(2),
        b"camera,npu" => Some(3),
        _ => None,
    }
}
