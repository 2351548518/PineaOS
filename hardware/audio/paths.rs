//! Capture and playback are separate physical paths. Duplex needs both.
pub fn endpoints(names: &[u8]) -> Option<u8> {
    match names {
        b"microphone" => Some(1),
        b"speaker" => Some(2),
        b"microphone,speaker" => Some(3),
        _ => None,
    }
}
