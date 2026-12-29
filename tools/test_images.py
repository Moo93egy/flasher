#!/usr/bin/env python3
"""Shows that the checks in images.py refuse the mistakes that would hurt a board."""
import struct

import images


def image(chip_id, size_code=3, payload=64):
    head = bytes([0xE9, 1, 2, size_code << 4]) + bytes(8) + struct.pack("<H", chip_id) + bytes(10)
    body = struct.pack("<II", 0, payload) + bytes(payload)
    return (head + body).ljust((len(head + body) + 16) & ~15, b"\0")


def table(*rows):
    return b"".join(b"\xaa\x50" + struct.pack("<BBII", t, s, o, z) + n.encode().ljust(16, b"\0") + bytes(4) for n, t, s, o, z in rows)


TABLE = table(("nvs", 1, 2, 0x9000, 0x5000), ("otadata", 1, 0, 0xE000, 0x2000), ("app0", 0, 16, 0x10000, 0x10000))
GOOD = [(0, image(9)), (0x8000, TABLE), (0xE000, bytes(0x2000)), (0x10000, image(9))]


def refused(parts, why, chip="ESP32-S3", mb=8, keeps=("nvs",)):
    try:
        images.check(parts, chip, mb, keeps)
    except images.BadImage as e:
        assert why in str(e), e
        return
    raise AssertionError(f"accepted, expected: {why}")


images.check(GOOD, "ESP32-S3", 8, ["nvs"])
refused(GOOD, "not ESP32-C3", chip="ESP32-C3")
refused(GOOD, "the board has 4 MB", mb=4)
refused(GOOD[:3] + [(0x11000, image(9))], "not an ESP image")
refused(GOOD[:3] + [(0x10000, image(5))], "app is for chip id 5")
refused(GOOD[:3] + [(0x10000, image(9, payload=0x10000))], "larger than its partition")
refused(GOOD[:2] + GOOD[3:], "otadata is not written")
refused([(0, GOOD[0][1].ljust(0x8800, b"\0"))] + GOOD[1:], "overlaps")
refused(GOOD[1:], "bootloader")
refused(GOOD + [(0x9000, bytes(16))], "nvs should be kept")
print("ok")
