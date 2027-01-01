# CalibraytAI V2 Storybooks

The public site serves four self-contained books under /storybook/ in contractor, supplier-connection, bmr-winchester and kbc. Append #v2 to open the new chapters. The supplier editions describe proposals. They imply no endorsement or signed agreement.

## Build

Run `python3 -B edition/build.py` at the repository root in a full checkout with the history of storybooks/site. The builder reuses the embedded artwork, fonts and calculator from archived commit 4540c609d2419c1b9babb3777791abeb961aabb8. Edit the V2 text in edition/chapters.py. Earlier screenshots are labelled for historical context. The V2 workflow reference is application build e4098d134.

## Check and publish

With Playwright Chromium and Poppler installed, run `python3 edition/check.py /path/to/empty-output-directory` to test navigation and layout at 320, 390, 820 and 1366 pixels and create offline PDFs. Keep generated evidence outside the site. Check supplier calculations against the application before changing the worksheet.

Back up and verify the four existing index.html files. Publish only the corresponding storybook/<edition>/index.html files from the tested revision. Preserve all other host paths. The historical installer is for the original migration only. Verify the public responses on both domains against the tested files.
