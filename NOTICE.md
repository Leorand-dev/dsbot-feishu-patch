# NOTICE

## Upstream attribution

This project patches a file that belongs to an upstream project:

- Project: **DS Bot** — <https://github.com/Fei-Craft/DS-Bot>
- Patched file: `src/host/im/platforms/feishu.js` (the Feishu / Lark platform adapter)
- Upstream licence: **Apache License 2.0** (as declared by the `ds-bot` package)

`patch-dsbot.py` contains **short verbatim fragments of that upstream file**
(the `old` anchors, and the unchanged parts of the `new` replacement blocks).
Those fragments exist only so the patcher can locate the exact text it has to
replace at run time.

- The copyright in those fragments, and in the upstream file as a whole, belongs
  to the upstream authors and contributors.
- This repository does **not** redistribute the upstream file, any other upstream
  source file, or any upstream binary, build artefact or package.
- This repository is **not** affiliated with, endorsed by, or supported by the
  upstream project. "DS Bot" and the upstream project names are used here only to
  describe what the patch targets.

## What this repository does contain

- `patch-dsbot.py` — the patcher, including the anchor fragments described above.
- Documentation, an example transcript, and an offline test harness written for
  this project.

## What it deliberately does not contain

- No copy of `feishu.js` or any other upstream source file.
- No upstream binaries, bundles or packaged releases.
- The test harness (`tests/`) needs a few upstream modules to run; it expects you
  to copy them from **your own installed copy** of ds-bot. Those copies are
  ignored by `.gitignore` so they can never be committed here.

## Licence of this repository

This repository is released under the **Apache License 2.0** as well — see
`LICENSE`. The upstream fragments quoted by the anchors are used under their
original licence, which is the same Apache License 2.0.

## Licence note for contributors

The anchors quote Apache-2.0 licensed text. Keep this repository under
Apache-2.0: relicensing it to a more permissive licence would drop the notices
that licence requires for those fragments. If you relicense, review that
relationship first.
