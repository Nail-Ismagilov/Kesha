from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch
import os

import gui


class DownloadProgressTests(TestCase):
    def test_batch_continues_after_failure(self):
        tasks = [("Rüden", "Max", part) for part in ("text", "photos")]
        with patch.object(gui, "get_pets_from_url", return_value=[{"name": "Max"}]) as fetch, \
                patch.object(gui, "Dog") as dog, patch.object(gui, "mark_download_done") as done:
            dog.return_value.redownload.side_effect = [OSError("Fehler"), None]
            errors = gui.download_tasks(tasks, MagicMock())
            self.assertEqual(errors, ["Max (Text): Fehler"])
            fetch.assert_called_once()
            done.assert_called_once_with(*tasks[1])

    def test_checkmarks_follow_dog_action_and_report(self):
        with TemporaryDirectory() as folder, patch.object(gui.report_module, "REPORT_PATH", folder), \
                patch.object(gui, "DOGS_PATH", folder), patch.object(gui, "insert_dog_link"):
            gender = "Rüden"
            report = Path(folder, f"{gender}_report.txt")
            Path(folder, gender, "Max").mkdir(parents=True)
            report.write_text("GEÄNDERT:\n    * Max\n    → Beschreibung geändert; Fotozahl geändert; Schutzgebühr geändert\n",
                              encoding="utf-8")

            def checked():
                output = MagicMock()
                batch = MagicMock()
                single = MagicMock()
                gui.show_changed_dogs(output, MagicMock(), "Max", gender, redownload=single,
                                      download_all=batch)
                labels = []
                for call in output.method_calls:
                    if call[0] == "add_download_button":
                        label, invoke = call.args
                        invoke()
                        if not label.startswith("Alle"):
                            part = {"Text neu laden": "text", "Fotos neu laden": "photos"}[label]
                            single.assert_called_with(gender, "Max", part)
                    elif call[0] == "insert" and call.args[1:] == (" ✔", "new"):
                        labels.append(label)
                self.assertEqual(single.call_count, 2)
                lines = [call.args[1:] for call in output.insert.call_args_list]
                self.assertTrue(any("Schutzgebühr" in line[0] for line in lines))
                if len(labels) == 2:
                    batch.assert_not_called()
                else:
                    parts = ["photos"] if labels else ["text", "photos"]
                    batch.assert_called_once_with([(gender, "Max", part) for part in parts])
                return labels

            gui.mark_download_done(gender, "Bello", "photos")
            self.assertEqual(checked(), [])
            gui.mark_download_done(gender, "Max", "text")
            self.assertEqual(checked(), ["Text neu laden"])
            gui.mark_download_done(gender, "Max", "photos")
            self.assertEqual(checked(), ["Text neu laden", "Fotos neu laden"])
            os.utime(report, (1000000000, 1000000000))
            self.assertEqual(checked(), [])
