import mimetypes

from django.test import SimpleTestCase


class StaticContentTypeTests(SimpleTestCase):
    def test_css_files_use_the_browser_supported_mime_type(self):
        content_type, _ = mimetypes.guess_type("site.css")

        self.assertEqual(content_type, "text/css")
