# Packaging and release

The ZIP installed in QGIS is the `gpf_extraction` folder of a tag. Only tracked files are packaged,
including the compiled translation.

1. Change the version in `gpf_extraction/metadata.txt` and add its entry to `CHANGELOG.md`.
2. Merge into `main` through a pull request. Changes under `web/` deploy the web page by themselves.
3. Tag the merge commit and push the tag:

    ```bash
    git tag vX.Y.Z
    git push origin vX.Y.Z
    ```

4. Build the ZIP:

    ```bash
    git archive --format=zip -o gpf_extraction-X.Y.Z.zip vX.Y.Z gpf_extraction
    ```

5. Create the GitHub release for the tag, attach the ZIP, and mark it as a pre-release while the
   plugin is experimental.
