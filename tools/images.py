"""Checks on ESP32 images, so a wrong chip, address or partition layout stops the build instead of reaching a board."""
import struct

CHIP_IDS = {"ESP32": 0, "ESP32-S2": 2, "ESP32-C3": 5, "ESP32-S3": 9, "ESP32-C6": 13}
BOOTLOADER_AT = {"ESP32": 0x1000, "ESP32-S2": 0x1000, "ESP32-C3": 0, "ESP32-S3": 0, "ESP32-C6": 0}
TABLE_AT = 0x8000
SECTOR = 0x1000


class BadImage(Exception):
    pass


def need(ok, message):
    if not ok:
        raise BadImage(message)


def read_table(flash):
    rows, at = [], TABLE_AT
    while flash[at:at + 2] == b"\xaa\x50":
        kind, sub, offset, size = struct.unpack("<BBII", flash[at + 2:at + 12])
        rows.append({"name": flash[at + 12:at + 28].rstrip(b"\0").decode(), "type": kind, "sub": sub, "offset": offset, "size": size})
        at += 32
    return rows


def check_header(flash, at, chip, what):
    need(flash[at] == 0xE9, f"{what} at {at:#x} is not an ESP image")
    found = struct.unpack("<H", flash[at + 12:at + 14])[0]
    need(found == CHIP_IDS[chip], f"{what} is for chip id {found}, not {chip}")


def image_length(flash, at):
    """Length of the app image from its segment headers, with checksum padding and hash."""
    pos = at + 24
    for _ in range(flash[at + 1]):
        size = struct.unpack("<I", flash[pos + 4:pos + 8])[0]
        pos += 8 + size
    length = (pos - at + 16) & ~15
    return length + (32 if flash[at + 23] else 0)


def check(parts, chip, flash_mb, keeps):
    """parts: [(offset, bytes)]. Raises BadImage, or returns the partition table."""
    size = flash_mb << 20
    flash = bytearray(b"\xff" * size)
    spans = []
    for offset, data in parts:
        need(data, f"part at {offset:#x} is empty")
        need(offset % SECTOR == 0, f"part at {offset:#x} does not start on a sector")
        end = (offset + len(data) + SECTOR - 1) & ~(SECTOR - 1)
        need(end <= size, f"part at {offset:#x} runs past {flash_mb} MB")
        for a, b in spans:
            need(end <= a or offset >= b, f"part at {offset:#x} overlaps another part")
        spans.append((offset, end))
        flash[offset:offset + len(data)] = data

    boot = BOOTLOADER_AT[chip]
    check_header(flash, boot, chip, "bootloader")
    header_mb = 1 << (flash[boot + 3] >> 4)
    need(header_mb <= flash_mb, f"bootloader is set to {header_mb} MB, the board has {flash_mb} MB")

    table = read_table(flash)
    need(table, "no partition table at 0x8000")
    for p in table:
        need(p["offset"] + p["size"] <= header_mb << 20, f"partition {p['name']} runs past the flash size")

    ota = next((p for p in table if (p["type"], p["sub"]) == (1, 0)), None)
    app = next((p for p in table if (p["type"], p["sub"]) == (0, 0)), None) or \
        next((p for p in table if (p["type"], p["sub"]) == (0, 16)), None)
    need(app, "no app partition")
    check_header(flash, app["offset"], chip, "app")
    need(image_length(flash, app["offset"]) <= app["size"], "app is larger than its partition")
    if ota:
        need(any(a <= ota["offset"] < b for a, b in spans), "otadata is not written, an older app slot could start instead")

    for name in keeps:
        p = next((p for p in table if p["name"] == name), None)
        need(p, f"partition {name} should be kept but is not in the table")
        need(all(b <= p["offset"] or a >= p["offset"] + p["size"] for a, b in spans), f"partition {name} should be kept but would be written")
    return table
