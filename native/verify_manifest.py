"""Verify the process manifest in a Win32 .res file read back by windres."""

from pathlib import Path
import struct
import sys
from xml.etree import ElementTree


def process_manifest(resources):
    offset = 0
    while offset < len(resources):
        size, header, type_tag, kind, id_tag, name = struct.unpack_from(
            "<IIHHHH", resources, offset
        )
        start = offset + header
        end = start + size
        if header < 16 or end > len(resources):
            raise ValueError("Truncated Windows resource")
        # Numeric RT_MANIFEST (24), CREATEPROCESS_MANIFEST_RESOURCE_ID (1).
        if (type_tag, kind, id_tag, name) == (0xFFFF, 24, 0xFFFF, 1):
            return resources[start:end]
        offset = (end + 3) & ~3
    raise ValueError("Missing process manifest")


if __name__ == "__main__":
    xml = process_manifest(Path(sys.argv[1]).read_bytes())
    if not xml or xml != Path(__file__).with_name("atmos.manifest").read_bytes():
        sys.exit("Empty or mismatched embedded Windows manifest")
    root = ElementTree.fromstring(xml)
    ns = "{urn:schemas-microsoft-com:asm.v1}"
    identity = root.find(ns + "assemblyIdentity")
    if (
        root.tag != ns + "assembly"
        or root.get("manifestVersion") != "1.0"
        or identity is None
        or identity.get("processorArchitecture") != "amd64"
        or identity.get("version") != sys.argv[2] + ".0"
    ):
        sys.exit("Windows manifest does not match the release version or target")
