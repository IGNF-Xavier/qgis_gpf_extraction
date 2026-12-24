# Manage translations

The texts in the code are in French. `gpf_extraction/resources/i18n/gpf_extraction_en.ts` gives the
English version, shown when QGIS is set to any language other than French.

## Requirements

`lrelease`, from the Qt Linguist tools (on Ubuntu: `sudo apt install qttools5-dev-tools`). If it is
not on the `PATH`, give its location in the `LRELEASE` environment variable.

## Workflow

1. Wrap every new text shown to the user: `self.tr("...")` in a class, `tr("...")` from
   `gpf_extraction.core.i18n` elsewhere (`tr_noop` for a constant translated when displayed).
   Use `"...{}".format(value)`, never an f-string inside `tr`.
2. Run:

    ```bash
    python tools/update_translations.py
    ```

3. Write the missing translations in the `.ts` file (listed by the command), then run it again.
4. Commit the `.ts` and the `.qm` files.
