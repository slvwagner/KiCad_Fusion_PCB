# Landing state, and measuring arrangement rather than presence

Measured on a wagniusMotion DI16DO8 layout review page, October 2026. Both failures were found in
one review cycle; neither was a bug in the drawing.

## The rejected landing state

The page's variant dropdown was populated in JavaScript from `Object.keys(D.variants)`, so the page
opened on whichever key the generator wrote first:

```js
const gnames = Object.keys(D.variants).length ? Object.keys(GC).filter(...) : [];
$('variant').innerHTML = keys.map(k => `<option value="${esc(k)}">${esc(k)}</option>`).join('');
// no explicit default -> browser selects the first option
```

The first key was `tray (before)` — the variant in which **0 of 289 parts are inside the 95 × 95 mm
outline**. The reviewer opened the page and said:

> *"most of the IO components are not placed inside the PCB nothing has been done … this is not
> accepted"*

The placement was complete. Measured from the page's own model against the outline:

| Variant | Parts inside the board |
|---|---|
| `tray (before)` — **the default** | **0 / 289** |
| `placed (after)` | **588 / 588, zero outside** |

Per group in the placed variant: Inputs 37+37+37+37, Outputs 24+24, BiSS 22, IO readback 20, shared
permission 11, rail monitors 8 each, supplies 3 each, bias 2 each — all inside.

A second page, same session, opened on `old (grouped)` and showed the baseline arrangement instead of
the spread under review. Same defect, different project.

### The fix

```python
model['default_variant'] = next((k for k in variants if 'placed' in k), list(variants)[0])
```

```js
$('variant').value = D.default_variant || keys[0];   // never rely on positional selection
$('variant').addEventListener('change', fit);
```

And in the automated check, assert the **landing state**, not just element counts:

```js
const v = await evaluate("document.getElementById('variant').value");
assert(v.includes('placed'), `page landed on ${v}`);
```

A count-based check passes identically on both variants, so it cannot catch this.

## Presence is not arrangement

B's page's own headless check asserted real things — tray 289 parts, placed 588, 4 holes, 5 cells, 0
open nets, and that the drawn content's bounding box lies inside the viewBox. Every one of those was
true, and the arrangement was still wrong.

The property the reviewer judges is **not** "are the parts inside the outline" but "does each group
occupy its own region". Measured with **own-share** — of the parts inside a group's own bounding box,
the fraction belonging to that group:

```python
inside_own   = len(ps)
inside_other = sum(1 for p in all_parts
                   if p['group'] != g and x0 <= p['x'] <= x1 and y0 <= p['y'] <= y1)
own_share = inside_own / (inside_own + inside_other)
```

Result on the 18 groups (placed variant):

| Group | bbox area | own-share |
|---|---|---|
| `Outputs 1-4` | **4,541 mm²** | **6.3 %** |
| `Rail monitor 1` | 725 mm² | 11.6 % |
| `Rail monitor 2` | 389 mm² | 16.3 % |
| `Supply VIO3` | 61 mm² | 30.0 % |
| `Outputs 5-8` | 514 mm² | 34.3 % |
| `BiSS single encoder` | 841 mm² | 34.9 % |
| *18-group average* | | **59.2 %** |

**Seven below 50 %.** `Outputs 1-4` is 24 parts smeared over roughly half the board. The reviewer's
phrase for this state — *"placed all over"* — is precise, and it is what a presence check reports as
green.

### Draw the metric, don't tabulate it

Label each group's box on the drawing with its own-share (`Outputs 1-4 · 6.3% own`). The reviewer then
judges from the artifact instead of cross-referencing a table, and the offending group is obvious at a
glance.

### Give the rework a numeric bar

"Arrange the groups" cannot be verified. "One group, one contiguous region, **≥ 80 % own-share for
every group**" can. Both sibling boards' rework briefs used that bar, with the before-numbers
attached so the improvement is provable.

## Checklist

1. Does the artifact's default view show the thing under review? Assert it.
2. What property is the reviewer actually judging? Measure that, not its proxy.
3. Is the metric visible on the artifact, not only in a table?
4. Does the rework instruction carry a number?
