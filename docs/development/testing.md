# Testing the plugin

Tests are written in 2 separate folders:

- `tests/unit`: testing code which is independent of QGIS API
- `tests/qgis`: testing code which depends on QGIS API

## Requirements

- QGIS with its Python (the tests are run with QGIS 3.44)

```bash
python -m pip install -U -r requirements/testing.txt
```

## Run all tests on Windows

From the repository root, in PowerShell:

```powershell
$env:QT_QPA_PLATFORM='offscreen'
& "C:\Program Files\QGIS 3.44\bin\python-qgis-ltr.bat" -m unittest discover -s tests -t .
```

The web page has its own tests: `cd web`, then `npm test`.

## Run tests with pytest

```bash
# run all tests with PyTest and Coverage report
python -m pytest

# run only unit tests with pytest launcher (disabling pytest-qgis)
python -m pytest -p no:qgis tests/unit

# run only QGIS tests with pytest launcher
python -m pytest tests/qgis

# run a specific test module using standard unittest
python -m unittest tests.unit.test_plg_metadata

# run a specific test function using standard unittest
python -m unittest tests.unit.test_plg_metadata.TestPluginMetadata.test_version_semver
```
