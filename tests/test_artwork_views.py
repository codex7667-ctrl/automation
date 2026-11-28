import unittest
from PIL import Image
from studio.story import artwork_views


class ArtworkViewsTest(unittest.TestCase):
    def test_detail_cut_keeps_duration_and_the_whole_print(self):
        im = Image.new("RGB", (100, 100), "red")
        im.paste("navy", (50, 0, 100, 100))
        cuts = list(
            artwork_views(
                im,
                101,
                [{"at": 0, "frame": "whole"}, {"at": 0.5, "frame": [0.25, 0.5, 0.4]}],
            )
        )
        self.assertEqual([(start, n) for start, n, _ in cuts], [(0, 50), (50, 51)])
        self.assertEqual(cuts[0][2].getpixel((0, 350)), (25, 34, 38))
        self.assertEqual(cuts[0][2].getpixel((850, 350)), (0, 0, 128))
        self.assertEqual(cuts[1][2].getpixel((1100, 350)), (255, 0, 0))
        with self.assertRaises(ValueError):
            list(
                artwork_views(
                    im, 8, [{"at": 0, "frame": "whole"}, {"at": 1, "frame": "fill"}]
                )
            )
