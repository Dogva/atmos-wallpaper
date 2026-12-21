// Only the digest is exposed in status or written to the local library.
use sha2::{Digest, Sha256};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Identity {
    Serial([u8; 32]),
    Interface([u8; 32]),
}

impl Identity {
    pub fn read(path: &str, edid: &[u8; 128]) -> Option<Self> {
        // desktop.c can supply a GDI name when interface discovery fails.
        // Never let a reusable DISPLAYn slot become a remembered assignment.
        if !path.starts_with(r"\\?\") {
            return None;
        }
        if let Some(hash) = serial_hash(edid) {
            return Some(Self::Serial(hash));
        }
        // Retain existing device-path keys for screens without a usable serial.
        Some(Self::Interface(Sha256::digest(path).into()))
    }

    pub fn key(self) -> String {
        let (Self::Serial(bytes) | Self::Interface(bytes)) = self;
        format!("{:x}", sha2::digest::Output::<Sha256>::from(bytes))
    }
}

fn serial_hash(block: &[u8; 128]) -> Option<[u8; 32]> {
    if block[..8] != [0, 255, 255, 255, 255, 255, 255, 0]
        || block[18] != 1
        || block.iter().copied().fold(0u8, u8::wrapping_add) != 0
    {
        return None;
    }
    // EDID 1.x provides a numeric serial and/or a text serial descriptor.
    // Bind both to the manufacturer and product code, independent of port.
    let mut hash = Sha256::new();
    hash.update(b"drift:edid:v1");
    hash.update(&block[8..12]);
    let number = u32::from_le_bytes(block[12..16].try_into().unwrap());
    let numeric = !matches!(number, 0 | u32::MAX | 0x01010101);
    if numeric {
        hash.update(b"n");
        hash.update(number.to_le_bytes());
    }
    for descriptor in block[54..126].as_chunks::<18>().0 {
        if descriptor[..5] != [0, 0, 0, 0xff, 0] {
            continue;
        }
        let text = descriptor[5..]
            .split(|c| matches!(c, 0 | b'\n'))
            .next()?
            .trim_ascii();
        if text.iter().all(|b| b.is_ascii_graphic() || *b == b' ')
            && text.iter().any(|b| b.is_ascii_alphanumeric() && *b != b'0')
            && !text.eq_ignore_ascii_case(b"unknown")
            && !text.eq_ignore_ascii_case(b"n/a")
        {
            hash.update(b"t");
            hash.update(text);
            return Some(hash.finalize().into());
        }
    }
    numeric.then(|| hash.finalize().into())
}

// Disqualify every colliding identity, including the first in enumeration order.
pub fn unique(ids: &[Option<Identity>], index: usize) -> Option<Identity> {
    let id = ids[index]?;
    (ids.iter().filter(|other| **other == Some(id)).count() == 1).then_some(id)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::session::Session;

    const A: &str = r"\\?\DISPLAY#model#dock-a";
    const B: &str = r"\\?\DISPLAY#model#dock-b";

    fn edid(number: u32, text: &str) -> [u8; 128] {
        let mut bytes = [0; 128];
        bytes[1..7].fill(255);
        bytes[8..12].copy_from_slice(&[0x10, 0xac, 0x34, 0x12]);
        bytes[12..16].copy_from_slice(&number.to_le_bytes());
        bytes[18] = 1;
        bytes[57] = 0xff;
        bytes[59..59 + text.len()].copy_from_slice(text.as_bytes());
        bytes[127] = 0u8.wrapping_sub(bytes.iter().copied().fold(0u8, u8::wrapping_add));
        bytes
    }

    #[test]
    fn same_model_on_same_port_does_not_inherit_home_assignment() {
        let home = edid(123, "");
        let work = edid(456, "");
        let key = |path, data| Identity::read(path, data).unwrap().key();
        let mut session = Session::default();
        session
            .displays
            .insert(key(A, &home), ("ember-cape".into(), true));
        let saved: Session =
            serde_json::from_slice(&serde_json::to_vec(&session).unwrap()).unwrap();
        assert!(!saved.displays.contains_key(&key(A, &work)));
        assert_eq!(saved.displays[&key(B, &home)], ("ember-cape".into(), true));
    }

    #[test]
    fn text_serial_distinguishes_screens_even_with_shared_numeric_serial() {
        assert_ne!(
            Identity::read(A, &edid(111, "HOME")),
            Identity::read(A, &edid(111, "WORK"))
        );
        assert_eq!(
            Identity::read(A, &edid(0, "HOME\n ")),
            Identity::read(B, &edid(0, "HOME"))
        );
    }

    #[test]
    fn no_serial_uses_windows_interface_never_display_number() {
        let mut bad = edid(45, "");
        bad[33] ^= 1;
        for block in [bad, [0; 128], edid(0, "000000"), edid(u32::MAX, "")] {
            let a = Identity::read(A, &block).unwrap();
            assert_eq!(a.key(), format!("{:x}", Sha256::digest(A)));
            assert_ne!(Some(a), Identity::read(B, &block));
        }
        for path in ["", "DISPLAY2", r"\\.\DISPLAY2"] {
            assert!(Identity::read(path, &[0; 128]).is_none());
        }
    }

    #[test]
    fn duplicate_ids_block_both_targets() {
        let a = Identity::read(A, &edid(123, ""));
        let b = Identity::read(B, &edid(123, ""));
        let laptop = Identity::read(B, &edid(456, ""));
        let ids = [a, laptop, b];
        assert_eq!(unique(&ids, 0), None);
        assert_eq!(unique(&ids, 1), laptop);
        assert_eq!(unique(&ids, 2), None);
    }
}
