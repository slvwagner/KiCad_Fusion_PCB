# Download panels that resolve from `file://`

A review artifact should be able to hand over the files it is about. On a self-contained page opened
from disk, that is more fiddly than it looks.

## Copy the files beside the page

A relative link to another directory is blocked or inconsistent from `file://`, so copy the snapshot
in:

```
<page-dir>/<page>.html
<page-dir>/downloads/<snapshot>/*.f3z *.flbr *.lbr manifest.json
```

## Percent-encode the href

These filenames contain spaces (`to fusion <project> <rev>.f3z`), and a raw space in a `file://` href
resolves inconsistently — which is how a dead link ships looking fine:

```python
from urllib.parse import quote
files.append({
    "name": p.name,                                   # raw, for display
    "href": "downloads/" + folder + "/" + quote(p.name),   # encoded, for the anchor
    ...
})
```

Keep the raw name for display and the encoded form for the href; escaping the display text is a
separate concern (`esc()` for HTML entities, `quote()` for URLs).

## Fail closed on an empty folder

```python
if not files:
    raise SystemExit(f"no files under downloads/{folder} - refusing to render dead links")
```

An anchor to nothing is worse than no anchor.

## Read the designation from the artifact's own manifest

Upload snapshots often name their own preferred files:

```python
man = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
pref[man.get("preferred_upload", "")]  = "preferred upload"
pref[man.get("preferred_library", "")) = "preferred library"
```

Tag those rows on the page. The reader should not have to open a manifest to learn which file is the
upload and which is the library.

## Cross-check each file against the manifest's own bindings

Hash every copied file and show the verdict per row, so a package that drifted from its manifest is
visible rather than quietly listed:

```python
key = str(p.relative_to(board_dir)).replace("\\", "/")   # e.g. "fab/gerbers/blink-F_Cu.gtl"
recorded = bindings.get(key, bindings.get(p.name))
status = "match" if recorded == digest else ("unbound" if recorded is None else "MISMATCH")
```

**Get the key shape right.** A bare-filename lookup against a manifest that binds by relative path
marks every file "unbound" — a page that renders perfectly while checking nothing.

## State what you verified

Proving a download panel works has layers; report which one you reached:

- **Verified:** all six targets exist on disk with sizes matching the page's model; every href is
  percent-encoded (no raw spaces); one target was opened through the browser, so the `file://` path
  is genuinely reachable.
- **Not verified:** a full-size transfer (the mechanism was tested on the 2 KB file, not the 42 MB
  one).

Also cross-check a hash you can check independently — the page's recorded `.f3z` sha256 matching the
manifest's own recorded value for the same file is free corroboration that the copy is the artifact.
