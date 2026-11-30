import unittest

from ui.controller_log_page import AnsiLogParser


class AnsiLogParserTests(unittest.TestCase):
    def test_controller_colors_and_plain_export(self):
        parser = AnsiLogParser()
        spans = parser.feed("\x1b[1;32;40m在线日志\x1b[0;37;40m\r\n")
        self.assertEqual(spans, [("在线日志", (2, 0, True)), ("\n", (7, 0, False))])
        self.assertEqual("".join(text for text, _ in spans), "在线日志\n")

    def test_every_possible_chunk_boundary(self):
        sample = "前缀\x1b[1;32;40m日志\x1b[0;37;40m\r\n"
        expected = AnsiLogParser().feed(sample)
        expected_chars = [(char, style) for text, style in expected for char in text]
        for split in range(len(sample) + 1):
            parser = AnsiLogParser()
            spans = parser.feed(sample[:split]) + parser.feed(sample[split:])
            self.assertEqual([(char, style) for text, style in spans for char in text],
                             expected_chars, f"split={split}")

    def test_reset_bright_colors_and_unsupported_controls(self):
        parser = AnsiLogParser()
        spans = parser.feed("\x1b[91;104mA\x1b[2KB\x1b[mC")
        self.assertEqual(spans, [("A", (9, 12, False)),
                                 ("B", (9, 12, False)), ("C", (7, 0, False))])

    def test_style_survives_between_messages(self):
        parser = AnsiLogParser()
        self.assertEqual(parser.feed("\x1b[31m"), [])
        self.assertEqual(parser.feed("error"), [("error", (1, 0, False))])


if __name__ == "__main__":
    unittest.main()
