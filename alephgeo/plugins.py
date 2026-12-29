"""Plugins: installed packages that make files from a saved capture, as a command and in the dashboard.

A package offers one through an entry point in the "alephgeo.plugins" group; see docs/plugins.md.
"""

import json
import os
import re
import sys
import time
import traceback
from dataclasses import asdict, dataclass, field, fields, replace
from functools import cache, partial
from importlib.metadata import entry_points
from pathlib import Path
from typing import Callable, get_type_hints

from . import capture
from .common import RequestError, now, number, write_json

# The file that shows each source is saved.
FILES = dict(streetview="streetview/photos.geojson", satellite="satellite.tif", osm="map.osm", terrain="terrain.tif",
             mesh="mesh.glb")
# A plugin's name is its command and its folder inside the capture, so it cannot be one of Aleph's.
RESERVED = {"resolve", "capture", "dashboard", *capture.SOURCES}
RESERVED_OPTIONS = {"help", "json", "folder", "command", "plugin"}


def option(default, help, *, label=None, unit="", choices=(), group=""):
    """A field of a plugin's options; label and unit are shown in the dashboard, group is a heading."""
    return field(default=default, metadata=dict(help=help, label=label, unit=unit, choices=choices, group=group))


@dataclass
class NoOptions:
    pass


@dataclass
class Result:
    """What a run made: its files, the most useful first, and short facts to show with them.

    If the first file is an HTML page, the dashboard shows it in place of the map.
    """

    files: list
    facts: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Plugin:
    """A tool that makes files from a saved capture.

    run(capture, output, options, progress) gets the capture folder, the plugin's own folder inside it, an instance
    of options, and progress(phase, done, total). It writes only inside output and returns a Result. Stopping a run
    raises from progress, so long work should call it often.
    """

    title: str
    help: str
    run: Callable
    options: type = NoOptions  # A dataclass of bool, int, float, and str fields made with option().
    needs: tuple = ()  # Sources the capture must have saved, such as ("mesh", "osm").
    phases: Callable = None  # phases(capture, output): seconds that each phase of a run may take, by name, in order.
    name: str = ""  # Set by load() from the entry point.

    def __post_init__(self):
        if unknown := set(self.needs) - FILES.keys():
            raise ValueError(f"unknown sources in needs: {', '.join(sorted(unknown))}.")
        for item in self.describe():
            if item["name"] in RESERVED_OPTIONS:
                raise ValueError(f"the option name {item['name']} is reserved.")
            convert(item, item["default"])

    def describe(self):
        """Options as plain data, from which the command line and the dashboard form are made."""
        types = get_type_hints(self.options)
        return [dict(name=f.name, type=types[f.name].__name__, default=f.default, help=f.metadata.get("help") or "",
                     label=f.metadata.get("label") or f.name.replace("_", " ").capitalize(),
                     unit=f.metadata.get("unit") or "", choices=list(f.metadata.get("choices") or ()),
                     group=f.metadata.get("group") or "")
                for f in fields(self.options)]

    def missing(self, folder):
        """Needed sources that a capture has not saved."""
        return [source for source in self.needs if not (folder / FILES[source]).is_file()]

    def estimate(self, folder):
        """Seconds that each phase of a run may take; empty if the plugin does not tell."""
        return self.phases(folder, folder / self.name) if self.phases else {}

    def prepare(self, folder, values):
        """Check the capture and the option values; the returned function does the work, given progress."""
        items = {item["name"]: item for item in self.describe()}
        if unknown := values.keys() - items.keys():
            raise ValueError(f"Unknown {self.name} options: {', '.join(sorted(unknown))}.")
        options = self.options(**{name: convert(items[name], value) for name, value in values.items()})
        capture.load(folder, check_files=False)
        if missing := self.missing(folder):
            raise ValueError(f"{self.name} needs these sources: {', '.join(self.needs)}. "
                             f"Not saved in this capture: {', '.join(missing)}.")
        return partial(self.make, folder, options)

    def make(self, folder, options, progress):
        """Run the plugin and list what it made in result.json, inside its folder."""
        output, started = folder / self.name, time.monotonic()
        output.mkdir(exist_ok=True)
        try:
            result = self.run(folder, output, options, progress)
            files = [Path(file).resolve().relative_to(output.resolve()).as_posix() for file in result.files]
            record = dict(options=asdict(options), facts=result.facts, files=files, finished_at=now(),
                          seconds=round(time.monotonic() - started))
            write_json(output / "result.json", record)
        except (OSError, ValueError, RequestError):
            raise
        except (Exception, SystemExit) as error:
            traceback.print_exc()  # A bug: the plugin's author needs more than its message.
            raise RequestError("plugin_failed", f"{self.name} failed: {type(error).__name__}: {error}") from error
        return dict(record, command=self.name, status="complete", folder=str(output),
                    files=[str(output / file) for file in files])

    def saved(self, folder):
        """The last result, or None: options, facts, file sizes by name in the capture, and the folder they share."""
        output = folder / self.name
        try:
            record = json.loads((output / "result.json").read_text(encoding="utf-8"))
            recorded = (output / "result.json").stat().st_mtime_ns
            files = {output / file: (output / file).stat() for file in record["files"]}
            if any(stat.st_mtime_ns > recorded for stat in files.values()):
                return None  # A later run changed them and did not finish.
            return dict(options=record["options"], facts=record["facts"], finished_at=record["finished_at"],
                        seconds=record.get("seconds"),
                        files={file.relative_to(folder).as_posix(): stat.st_size for file, stat in files.items()},
                        folder=os.path.commonpath([file.parent for file in files] or [output]))
        except (OSError, ValueError, KeyError, TypeError):
            return None  # Never run, or its files were deleted.


def convert(item, value):
    """Check an option value from the command line or JSON."""
    name, kind, choices = item["label"], item["type"], item["choices"]
    if kind in ("int", "float"):
        value = number(value, name, whole=kind == "int")
        value = float(value) if kind == "float" else value
    elif kind not in ("bool", "str") or type(value).__name__ != kind:
        raise ValueError(f"{name}: use {dict(bool='true or false', str='text').get(kind, 'a bool, int, float, or str')}.")
    if choices and value not in choices:
        raise ValueError(f"{name}: choose {', '.join(map(str, choices))}.")
    return value


@cache
def load():
    """Installed plugins by name; one that cannot be used is reported and left out."""
    found = {}
    for entry in entry_points(group="alephgeo.plugins"):
        try:
            if entry.name in RESERVED or entry.name in found:
                raise ValueError("its name is already taken.")
            if not re.fullmatch("[a-z][a-z0-9-]*", entry.name):
                raise ValueError("its name can only have lowercase letters, digits, and dashes.")
            found[entry.name] = replace(entry.load(), name=entry.name)
        except Exception as error:
            print(f"alephgeo: skipped the plugin {entry.name}: {error}", file=sys.stderr)
    return found
