# Plugins

A plugin makes files from a saved capture. It is a separate Python package: once installed, it becomes a command and a form in the dashboard.

## Use a plugin

Install it in the same environment as Aleph, then run it on a capture:

```sh
python -m pip install ./aleph-tags
alephgeo tags captures/aleph-20261025T101500Z-abc123 --tag shop
```

`alephgeo --help` lists the installed plugins, and `alephgeo NAME --help` their options. In the dashboard, open a capture and choose one under **Plugins** to set its options, run it, and see what it made. From then on the form starts from the options of what you see, and asks for another run only once you change them. Restart the dashboard to see a plugin installed while it was open.

Each plugin writes in its own folder inside the capture. `result.json` in that folder lists the options, facts, files, and time of the last finished run.

A plugin can do anything you can do on your computer, so only install the ones you trust.

## Write a plugin

A package needs a module and a `pyproject.toml`. This one lists the OSM objects that have a given tag.

`aleph_tags.py`:

```python
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from alephgeo.plugins import Plugin, Result, option


@dataclass
class Options:
    tag: str = option("shop", "OSM tag to look for")
    limit: int = option(1000, "most objects to list", label="At most", unit="objects")
    named: bool = option(False, "skip objects without a name")


def run(capture, output, options, progress):
    rows = []
    elements = list(ET.parse(capture / "map.osm").getroot())
    for done, element in enumerate(elements):
        progress("Reading the map", done, len(elements))
        tags = {tag.get("k"): tag.get("v") for tag in element.iter("tag")}
        if options.tag in tags and ("name" in tags or not options.named):
            rows.append(f"{element.tag}/{element.get('id')}\t{tags[options.tag]}\t{tags.get('name', '')}")
    path = output / "objects.tsv"
    path.write_text("\n".join(rows[:options.limit]), encoding="utf-8")
    return Result([path], {"Found": len(rows)})


plugin = Plugin("Tag list", "List the OSM objects that have a tag", run, Options, needs=("osm",))
```

`pyproject.toml`:

```toml
[project]
name = "aleph-tags"
version = "0.1.0"

[project.entry-points."alephgeo.plugins"]
tags = "aleph_tags:plugin"
```

The name of the entry point is the command and the output folder. Use lowercase letters, digits, and dashes. While developing, install the package with `pip install -e`.

### run

| Argument | Description |
| --- | --- |
| `capture` | Path of the [capture folder](cli.md#capture-folder), to read only |
| `output` | Path of the plugin's folder inside it. It keeps the files of earlier runs |
| `options` | The chosen values, as an instance of the options dataclass |
| `progress(phase, done=0, total=None)` | Shows how far the work is. Stopping a run raises from it, so call it often |

It returns `Result(files, facts)`: the files it made, the most useful first, and optional short facts to show with them. If the first file is an HTML page, the dashboard shows it in place of the map.

If a run fails or is stopped, the dashboard keeps the previous result, unless the run already changed some of its files.

Raise `ValueError` to tell the user why the work cannot be done. An unexpected error is reported as a bug, with its traceback in the terminal.

### Options

Each field of the dataclass is a `bool`, `int`, `float`, or `str` made with `option(default, help)`. A field called `width_mm` becomes `--width-mm`. Optional settings:

| Setting | Description |
| --- | --- |
| `label`, `unit` | Texts for the dashboard (default: the field name, no unit) |
| `choices` | The only values allowed |
| `group` | Heading to put the option under. In the dashboard, a group whose name starts with `Advanced` starts closed |

To check values further, raise `ValueError` in `__post_init__`.

### Plugin

`needs` names the sources the capture must have: `streetview`, `satellite`, `osm`, `terrain`, or `mesh`. Without them the plugin does not start.

`phases` tells how long a run may take. It is a function of `capture` and `output` that returns the seconds of each phase, in order, by the name `run` gives to `progress`. The dashboard shows their total before a run, then a list of the phases with the time left, which it corrects as the work goes on. For the plugin above:

```python
def phases(capture, output):
    return {"Reading the map": (capture / "map.osm").stat().st_size / 5e6}


plugin = Plugin("Tag list", "List the OSM objects that have a tag", run, Options, needs=("osm",), phases=phases)
```

Aleph imports every plugin each time it starts, so import heavy packages inside `run`.
