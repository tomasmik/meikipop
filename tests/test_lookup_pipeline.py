import unittest
from types import SimpleNamespace

from meikipop.ocr.hit_scan import HitScanner
from meikipop.ocr.interface import BoundingBox, Paragraph, Word


class FakeInput:
    def __init__(self, position=(145, 300)):
        self.position = position

    def get_mouse_pos(self):
        return self.position


class FakeScreenManager:
    def __init__(self, geometry=(100, 200, 400, 200)):
        self.geometry = geometry

    def get_scan_geometry(self):
        return self.geometry


class LookupPipelineTests(unittest.TestCase):
    def test_hit_scan_keeps_lookup_text_and_ocr_context_together(self):
        word = Word('食べました', '', BoundingBox(0.5, 0.5, 0.8, 0.5))
        paragraph = Paragraph(
            '昨日、食べました。',
            [
                Word('昨日、', '', BoundingBox(0.05, 0.5, 0.1, 0.5)),
                word,
            ],
            BoundingBox(0.5, 0.5, 1.0, 0.8),
            False,
        )
        scanner = HitScanner(SimpleNamespace(), FakeInput(), FakeScreenManager())

        target = scanner.hit_scan([paragraph])

        self.assertIsNotNone(target)
        self.assertEqual(target.paragraph_text, '昨日、食べました。')
        self.assertEqual(target.lookup_text, '食べました。')
        self.assertEqual(target.character_index, 3)

    def test_hit_scan_rejects_uninitialized_geometry(self):
        screen_manager = SimpleNamespace(get_scan_geometry=lambda: (0, 0, 0, 0))
        scanner = HitScanner(SimpleNamespace(), FakeInput(), screen_manager)
        paragraph = Paragraph(
            '猫',
            [Word('猫', '', BoundingBox(0.5, 0.5, 1.0, 1.0))],
            BoundingBox(0.5, 0.5, 1.0, 1.0),
            False,
        )

        self.assertIsNone(scanner.hit_scan([paragraph]))

    def test_horizontal_hit_uses_pointed_character_within_word(self):
        paragraph = Paragraph(
            '食べました。',
            [Word('食べました', '', BoundingBox(0.5, 0.5, 0.5, 0.2))],
            BoundingBox(0.5, 0.5, 0.8, 0.4),
            False,
        )
        scanner = HitScanner(
            SimpleNamespace(),
            FakeInput((500, 500)),
            FakeScreenManager((0, 0, 1000, 1000)),
        )

        target = scanner.hit_scan([paragraph])

        self.assertEqual(target.character_index, 2)
        self.assertEqual(target.lookup_text, 'ました。')

    def test_vertical_hit_uses_vertical_character_position(self):
        paragraph = Paragraph(
            '日本語',
            [Word('日本語', '', BoundingBox(0.5, 0.5, 0.2, 0.6))],
            BoundingBox(0.5, 0.5, 0.4, 0.8),
            True,
        )
        scanner = HitScanner(
            SimpleNamespace(),
            FakeInput((500, 500)),
            FakeScreenManager((0, 0, 1000, 1000)),
        )

        target = scanner.hit_scan([paragraph])

        self.assertEqual(target.character_index, 1)
        self.assertEqual(target.lookup_text, '本語')

    def test_hit_scan_supports_negative_screen_coordinates(self):
        paragraph = Paragraph(
            '猫',
            [Word('猫', '', BoundingBox(0.5, 0.5, 0.5, 0.5))],
            BoundingBox(0.5, 0.5, 0.8, 0.8),
            False,
        )
        scanner = HitScanner(
            SimpleNamespace(),
            FakeInput((-300, -100)),
            FakeScreenManager((-500, -200, 400, 200)),
        )

        self.assertEqual(scanner.hit_scan([paragraph]).lookup_text, '猫')

    def test_hit_scan_returns_none_outside_paragraph_or_without_words(self):
        paragraph = Paragraph(
            '猫',
            [Word('猫', '', BoundingBox(0.5, 0.5, 0.2, 0.2))],
            BoundingBox(0.5, 0.5, 0.3, 0.3),
            False,
        )
        empty_paragraph = Paragraph(
            '猫',
            [],
            BoundingBox(0.1, 0.1, 0.2, 0.2),
            False,
        )
        scanner = HitScanner(
            SimpleNamespace(),
            FakeInput((950, 950)),
            FakeScreenManager((0, 0, 1000, 1000)),
        )

        self.assertIsNone(scanner.hit_scan([paragraph, empty_paragraph]))

    def test_hit_scan_clamps_word_right_edge_to_last_character(self):
        paragraph = Paragraph(
            '日本語',
            [Word('日本語', '', BoundingBox(0.5, 0.5, 0.6, 0.2))],
            BoundingBox(0.5, 0.5, 0.8, 0.4),
            False,
        )
        scanner = HitScanner(
            SimpleNamespace(),
            FakeInput((800, 500)),
            FakeScreenManager((0, 0, 1000, 1000)),
        )

        target = scanner.hit_scan([paragraph])

        self.assertEqual(target.character_index, 2)
        self.assertEqual(target.lookup_text, '語')


if __name__ == '__main__':
    unittest.main()
