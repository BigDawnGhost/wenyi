//! Lowercase hexadecimal text for digests stored in manifests and identifiers.

pub(crate) fn hex(digest: impl AsRef<[u8]>) -> String {
    digest
        .as_ref()
        .iter()
        .map(|byte| format!("{byte:02x}"))
        .collect()
}

#[cfg(test)]
mod tests {
    use sha2::{Digest, Sha256};

    #[test]
    fn hex_keeps_leading_zeros() {
        assert_eq!(super::hex([0x00, 0x0f, 0xa0]), "000fa0");
        assert_eq!(
            super::hex(Sha256::digest("译文0")),
            "0edd1638c750077227ad95db07a463ecd08d1f72aa0e9a36c686447a585a8547"
        );
    }
}
