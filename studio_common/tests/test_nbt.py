import unittest

from studio_common.nbt import decode, encode, typed


class NBT(unittest.TestCase):
    def test_java_bytes(self):
        # Named compound with a signed int and DataOutput.writeUTF-style NUL/surrogates.
        raw = bytes.fromhex("0a00000300016efffffffe080001730008c080eda0bdedb88000")
        obj = {"n": -2, "s": "\0😀"}
        self.assertEqual(decode(raw), obj)
        self.assertEqual(encode(obj, compress=False), raw)

    def test_numeric_widths(self):
        obj = {
            "short": typed("short", -2),
            "float": typed("float", 1.25),
            "double": 1.25,
            "byte": typed("byte", 1),
            "long": typed("long", -(2**63)),
            "ints": typed("int_array", [1, 0, 2**31 - 1]),
            "bytes": typed("byte_array", [-128, 127]),
            "longs": typed("long_array", [-1, 2**62]),
            "nested": [[{"色": "金"}], []],
        }
        self.assertEqual(decode(encode(obj)), obj)
        self.assertEqual(encode(obj), encode(obj))

    def test_malformed(self):
        for raw in (
            "0a",
            "0a00000000",
            "0a00000900010001ffffffff",
            "0a0000070001667fffffff",
            "0a00000d000100",
            "0a00000100016101010001610200",
        ):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                decode(bytes.fromhex(raw))
        for obj in ({"mixed": [1, "a"]}, {"b": typed("byte", 256)}, {"bad": float("inf")}):
            with self.assertRaises(ValueError):
                encode(obj)
