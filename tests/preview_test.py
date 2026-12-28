"""Preview's documents: turning, cropping, marking, page order, and what is written to disk. Needs GTK and pypdf."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "apps", "preview"))
try:
    import cairo
    import pypdf  # noqa: F401
    import document
except (ImportError, ValueError):
    document = None


@unittest.skipUnless(document, "needs GTK, Poppler, pycairo and pypdf")
class DocumentTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.mkdtemp()

    def pdf(self, name="a.pdf", words=("first page", "second page")):
        path = os.path.join(self.folder, name)
        surface = cairo.PDFSurface(path, 300, 400)
        cr = cairo.Context(surface)
        cr.set_font_size(20)
        for word in words:
            cr.move_to(40, 60)
            cr.show_text(word)
            cr.show_page()
        surface.finish()
        return path

    def png(self, width=40, height=20):
        path = os.path.join(self.folder, "p.png")
        surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        cr = cairo.Context(surface)
        cr.set_source_rgb(0, 0, 1)
        cr.paint()
        surface.write_to_png(path)
        return path

    def test_points_go_there_and_back_when_turned_and_cropped(self):
        page = document.Document(self.pdf()).pages[0]
        page.crop = (10, 20, 100, 200)
        for turn in (0, 90, 180, 270):
            page.rotation = turn
            x, y = page.matrix(2).transform_point(30, 50)
            width, height = page.view_size()
            self.assertTrue(0 <= x <= width * 2 and 0 <= y <= height * 2, (turn, x, y))
            back = page.to_page(2, x, y)
            self.assertAlmostEqual(back[0], 30)
            self.assertAlmostEqual(back[1], 50)

    def test_save_keeps_text_order_marks_and_turns(self):
        doc = document.Document(self.pdf())
        doc.remember()
        doc.pages.reverse()
        doc.pages[0].rotation = 90
        doc.pages[1].marks.append({"kind": "rectangle", "color": (1, 0, 0), "width": 2, "points": [(5, 5), (60, 60)]})
        doc.pages += document.load_pages(self.png())
        doc.save()
        again = document.Document(doc.path)
        self.assertEqual(len(again.pages), 3)
        self.assertIn("second page", again.pages[0].text()[0])
        self.assertIn("first page", again.pages[1].text()[0])
        self.assertEqual([round(v) for v in again.pages[0].size], [400, 300])
        self.assertFalse(again.changed)
        self.assertEqual(os.listdir(self.folder).count("a.pdf"), 1)
        self.assertFalse([n for n in os.listdir(self.folder) if n.startswith(".preview-")])

    def test_search_and_selection(self):
        page = document.Document(self.pdf()).pages[0]
        hit = page.find("first")[0]
        self.assertTrue(30 < hit[0] < 50 and 30 < hit[1] < 70, hit)
        letter = page.letter_at(hit[0] + 2, hit[1] + hit[3] / 2)
        self.assertEqual(page.text()[0][letter], "f")
        self.assertEqual(len(page.lines(letter, letter + 4)), 1)

    def test_picture_turn_crop_resize_and_undo(self):
        doc = document.Document(self.png())
        doc.resize(80, 40)
        doc.remember()
        doc.pages[0].rotation = 90
        doc.pages[0].crop = (0, 0, 40, 40)
        doc.undo()
        self.assertEqual((doc.pages[0].rotation, doc.pages[0].crop), (0, None))
        doc.pages[0].rotation = 90
        target = os.path.join(self.folder, "out.jpg")
        doc.save(target)
        self.assertEqual(document.Document(target).pages[0].size, (40, 80))

    def test_refuses_a_kind_it_cannot_write(self):
        doc = document.Document(self.png())
        with self.assertRaises(ValueError):
            doc.save(os.path.join(self.folder, "out.xyz"))


if __name__ == "__main__":
    unittest.main()
