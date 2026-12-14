import unittest
from pathlib import Path

from deploy import disks
from nido.config import Config, parse

EXAMPLE = (Path(__file__).parents[1] / "deploy/nido.toml.example").read_text(encoding="utf-8")


class ConfigTests(unittest.TestCase):
    def test_example_and_defaults(self):
        config = parse(EXAMPLE.replace('mode = "ro"', ''))
        self.assertEqual(config.disks, (disks.Disk("media", "0123456789ABCDEF", "ntfs", "ro"),))
        self.assertEqual(config.shares, (disks.Share("movies", "media", "Movies", "/Movies"),))
        self.assertEqual(parse(config.render()), config)

    def test_round_trip_roots_and_unicode(self):
        config = Config((disks.Disk("local", "ab12", "ext4", "rw"),), (
            disks.Share("docs", "local", ".", "/Documents", "rw"),
            disks.Share("other", "home", '资料 "副本"', "/Other", local_path="/srv/public"),
        ))
        self.assertEqual(parse(config.render()), config)
        self.assertEqual(parse(Config().render()), Config())

    def test_invalid_intent(self):
        for text in (
            "version = true", "version = 1.0", "version = 1\ndisks = {}",
            EXAMPLE + 'password = "bad"', EXAMPLE.replace('"ntfs"', '42'),
            EXAMPLE.replace('ntfs', 'ntfs #'), EXAMPLE.replace("Movies", "../other"),
            EXAMPLE.replace("media:/", "missing:/"), EXAMPLE.replace("media:/", "local:media:/"),
            EXAMPLE.replace('mode = "ro"', 'mode = "rw"').replace('mode = "rw"', 'mode = "ro"', 1),
            EXAMPLE + EXAMPLE[EXAMPLE.index("[[disks]]"):].replace("media", "second"),
            EXAMPLE + EXAMPLE[EXAMPLE.index("[[shares]]"):].replace("movies", "nested").replace(
                'path = "/Movies"', 'path = "/Movies/More"'),
        ):
            with self.subTest(text=text), self.assertRaises(ValueError):
                parse(text)
