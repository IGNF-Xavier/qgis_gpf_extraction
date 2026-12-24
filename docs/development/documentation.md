# Documentation

The user documentation is `web/aide.html` (published with the web page, screenshots in `web/aide/`)
and the two README files of `gpf_extraction/`, shipped in the ZIP. Update them, and the screenshots,
with every change of behaviour.

The demonstration video of the help page is generated, without touching any open QGIS session:

```bash
python-qgis-ltr.bat tools/demo_video.py render FOLDER
python tools/demo_video.py encode FOLDER
```

The first command draws the frames and writes `web/aide/demo.vtt`; the second needs the `av` package.

Project uses Sphinx to generate documentation from docstrings (documentation in-code) and custom pages written in Markdown (through the [MyST parser](https://myst-parser.readthedocs.io/en/latest/)).

## Build documentation website

To build it:

```bash
# install aditionnal dependencies
python -m pip install -U -r requirements/documentation.txt
# build it
sphinx-build -b html -d docs/_build/cache -j auto -q docs docs/_build/html
```

Open `docs/_build/index.html` in a web browser.

## Write documentation using live render

```bash
sphinx-autobuild -b html docs/ docs/_build
```

Open <http://localhost:8000> in a web browser to see the HTML render updated when a file is saved.
