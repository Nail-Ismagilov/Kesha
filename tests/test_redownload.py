from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch

from bs4 import BeautifulSoup

from source.dogs import Dog


class RedownloadTests(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.dog = Dog({"name": "bella", "url": "https://example.test/bella/"}, "Hündinen")
        self.dog.get_path = lambda: self.folder
        self.originals = {"bella.txt": b"old text", "bella1.jpg": b"old first",
                          "bella2.jpg": b"old second", "extra.jpg": b"keep"}
        for name, content in self.originals.items():
            (self.folder / name).write_bytes(content)

    def files(self):
        return {file.name: file.read_bytes() for file in self.folder.iterdir()}

    def test_text_replaces_only_the_description(self):
        soup = BeautifulSoup('<div id="page-content">Name: Bella\nNeue Beschreibung</div>', 'html.parser')
        with patch("source.dogs.fetch_soup", return_value=soup):
            self.dog.redownload("text")
        files = self.files()
        self.assertIn(b"Neue Beschreibung", files.pop("bella.txt"))
        self.assertEqual(files, {name: data for name, data in self.originals.items() if name != "bella.txt"})

    def download_photos(self, *bodies):
        links = ''.join(f'<div class="img-box-shadow"><a href="/photo-{i}.jpg"></a></div>'
                        for i, _ in enumerate(bodies))
        soup = BeautifulSoup(f'<div class="gal-container">{links}</div>', 'html.parser')
        images = MagicMock()
        responses = []
        for body in bodies:
            response = MagicMock()
            response.__enter__.return_value = response
            response.headers = {"Content-Type": "image/jpeg"}
            response.iter_content.return_value = iter(body)
            responses.append(response)
        images.get.side_effect = responses
        with patch("source.dogs.fetch_soup", return_value=soup), patch("source.dogs.SESSION", images):
            self.dog.redownload("photos")

    def test_photos_replace_the_gallery_and_remove_obsolete_numbered_files(self):
        self.download_photos([b"new first"])
        self.assertEqual(self.files(), {"bella.txt": b"old text", "bella1.jpg": b"new first", "extra.jpg": b"keep"})

    def test_incomplete_gallery_leaves_local_files_in_place(self):
        with self.assertRaisesRegex(ValueError, "Download ist leer"):
            self.download_photos([b"new first"], [])
        self.assertEqual(self.files(), self.originals)

    def test_failed_install_restores_the_original_gallery(self):
        replace = Path.replace

        def fail_second_install(source, target):
            if source.parent.name.startswith(".download-") and source.name == "bella2.jpg":
                raise PermissionError("file locked")
            return replace(source, target)

        with patch.object(Path, "replace", fail_second_install):
            with self.assertRaisesRegex(PermissionError, "file locked"):
                self.download_photos([b"new first"], [b"new second"])
        self.assertEqual(self.files(), self.originals)
