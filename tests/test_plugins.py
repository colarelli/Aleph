"""Run plugins as commands and dashboard tasks, with only the installed packages replaced."""

import json
import os
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import dataclass, replace
from importlib.metadata import EntryPoint
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from alephgeo import capture, plugins
from alephgeo.__main__ import main
from alephgeo.common import write_json
from alephgeo.dashboard import Dashboard
from alephgeo.geo import corners
from alephgeo.plugins import Plugin, Result, option

started = threading.Event()


@dataclass
class Options:
    scale: float = option(2, "scale of the copy, in %", unit="%")
    mode: str = option("copy", "what to do", choices=("copy", "wait", "break"))
    loud: bool = option(False, "write in capitals", group="Style")


def work(folder, output, options, progress):
    while options.mode == "wait":
        started.set()
        progress("Waiting")
    if options.mode == "break":
        raise KeyError("bug")
    text = (folder / "map.osm").read_text()
    (output / "copy.txt").write_text(text.upper() if options.loud else text)
    return Result([output / "copy.txt"], {"Scale": options.scale})


plugin = Plugin("Copy", "Copy the map", work, Options, needs=("osm",))
not_a_plugin = "text"


def installed(**values):
    entries = [EntryPoint(name, f"tests.test_plugins:{value}", "alephgeo.plugins") for name, value in values.items()]
    return patch("alephgeo.plugins.entry_points", return_value=entries)


class PluginTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.folder = self.root / "aleph-test"
        run = capture.plan(None, corners((0, 0, 1e-3, 1e-3)), {"include": ["osm"]}, Mock())
        write_json(self.folder / "manifest.json", run)
        (self.folder / "map.osm").write_text("map")
        plugins.load.cache_clear()
        self.addCleanup(plugins.load.cache_clear)

    def command(self, *args):
        with installed(copy="plugin"), redirect_stdout(StringIO()) as out, redirect_stderr(StringIO()) as self.errors:
            code = main(["copy", str(self.folder), "--json", *args])
        return code, json.loads(out.getvalue())

    def test_command_passes_typed_options_and_records_its_files(self):
        code, result = self.command("--scale", "3", "--loud")
        self.assertEqual((code, result["status"], result["facts"]), (0, "complete", {"Scale": 3.0}))
        self.assertEqual(Path(result["files"][0]).read_text(), "MAP")
        self.assertEqual(replace(plugin, name="copy").saved(self.folder)["files"], {"copy/copy.txt": 3})

    def test_missing_source_and_bad_option_are_refused_before_any_work(self):
        self.assertEqual(self.command("--mode", "other")[0], 2)
        (self.folder / "map.osm").unlink()
        code, result = self.command()
        self.assertEqual((code, result["error"]["code"]), (2, "invalid_arguments"))
        self.assertFalse((self.folder / "copy").exists())

    def test_failed_run_shows_the_bug_and_keeps_the_previous_result_until_its_files_change(self):
        self.command()
        code, result = self.command("--mode", "break")
        self.assertEqual((code, result["error"]["code"]), (1, "plugin_failed"))
        self.assertIn("Traceback", self.errors.getvalue())
        saved = replace(plugin, name="copy").saved
        self.assertEqual(saved(self.folder)["facts"], {"Scale": 2})
        later = (self.folder / "copy" / "result.json").stat().st_mtime + 1
        os.utime(self.folder / "copy" / "copy.txt", (later, later))
        self.assertIsNone(saved(self.folder))

    def test_unusable_plugins_are_left_out(self):
        with (installed(gone="missing", text="not_a_plugin", capture="plugin", copy="plugin"),
              redirect_stderr(StringIO()) as errors):
            self.assertEqual(list(plugins.load()), ["copy"])
        self.assertEqual(errors.getvalue().count("skipped the plugin"), 3)

    def test_dashboard_stops_a_running_plugin(self):
        with installed(copy="plugin"):
            app = Dashboard(self.root, self.root / "cache", False)
            self.assertEqual(app.handle("GET", ["api", "config"], {}, {})["plugins"][0]["options"][0]["unit"], "%")
            state = app.handle("POST", ["api", "captures", "aleph-test", "plugins", "copy"], {}, {"mode": "wait"})
            self.assertEqual((state["capture"], state["plugin"]), ("aleph-test", "copy"))
            self.assertTrue(started.wait(10))
            app.stop()
            app.job.thread.join(10)
            self.assertEqual(app.job_state()["state"], "stopped")
            self.assertEqual(app.detail("aleph-test")["plugins"], {"copy": dict(missing=[], result=None, seconds=0)})


if __name__ == "__main__":
    unittest.main()
