import struct
import tempfile
import unittest
import zipfile
from pathlib import Path

from audit_wheels import audit_wheels, wheel_architectures


def fixture_pe(machine, pe_kind=0x20B):
    data = bytearray(128)
    data[:2] = b"MZ"
    struct.pack_into("<I", data, 0x3C, 64)
    struct.pack_into("<4sH", data, 64, b"PE\0\0", machine)
    struct.pack_into("<H", data, 88, pe_kind)
    return bytes(data)


class WheelAudit(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)

    def wheel(self, platform, binaries):
        file = self.root / f"fixture-1.0-cp313-cp313-{platform}.whl"
        with zipfile.ZipFile(file, "w") as wheel:
            wheel.writestr("fixture/__init__.py", "")
            for name, content in binaries.items():
                wheel.writestr(name, content)
        return file

    def test_reports_each_arm64_binary(self):
        binaries = {"fixture/scip.pyd": fixture_pe(0xAA64), "fixture/libscip.dll": fixture_pe(0xAA64)}
        file = self.wheel("win_arm64", binaries)
        proof = audit_wheels(self.root)[file.name]
        self.assertEqual(proof["arm64_pe_entries"], list(binaries))
        self.assertEqual(len(proof["sha256"]), 64)

    def test_rejects_retagged_x64_or_non_pe32_plus(self):
        for content in (fixture_pe(0x8664), fixture_pe(0xAA64, 0x10B)):
            with self.subTest(content=content.hex()):
                file = self.wheel("win_arm64", {"fixture/sat.pyd": content})
                with self.assertRaises(ValueError):
                    wheel_architectures(file)

    def test_tags_must_match_binaries(self):
        with self.assertRaises(ValueError):
            wheel_architectures(self.wheel("win_arm64", {}))
        with self.assertRaises(ValueError):
            wheel_architectures(self.wheel("any", {"fixture/scip.pyd": fixture_pe(0xAA64)}))
