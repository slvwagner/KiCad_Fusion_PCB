# Making an artifact checkable: context, snapshot, and verdict shape

Three failures that survived every other check, from a session where generated review pages went to a
hardware reviewer for decisions. Each was found only because the *reader* could not use the page.

## 1. The context layer: a subset render cannot be judged

The page rendered bank 4 of a 4-bank board from the parallel agent's own model file. That model held
**72 parts** — bank 4's 69 roles plus 3 fixed encoder connectors — and nothing else. So the drawing
was a 95 × 95 mm outline with one cluster in it and empty board everywhere else.

The reviewer's verdict:

> *"I just found out that it place it inside the board but not at all as I suggested, this is placed
> all over nothing I like really"*
> *"this preview does not include the rest of the board so how can I check, pleas make sure I do not
> need to tell you that everytime"*

**A wider viewBox does not fix this.** The other 522 parts were not in the model, so expanding the
view just showed more empty background. The fix is a **context layer**:

- load the full source the change was derived from (here: the reference board's **594 parts**, read
  through the same loader the whole-board page already used) and draw them **dimmed**
  (`fill-opacity≈0.4`, no pads, no labels);
- draw the change on top, bright, with its own outline;
- put a **"Rest of the board"** toggle in the toolbar, default **on**;
- make the tight view a **button** ("Zoom to bank 4"), never the landing state.

Cost: one extra loader call and a few hundred polygons in the model. It turned an uncheckable page
into a checkable one.

**Generalisation.** Before shipping any artifact whose reader must *decide* something, ask: is the
data behind this the whole thing, or the subset that changed? If a subset, the subset is not enough —
the reader's judgement is comparative.

## 2. The snapshot line: numbers from a file someone is still writing

The page read the live agent's `bank4-route-test.json` and `respread-validation.json` while that
agent was mid-run. Three renders, minutes apart, of the *same* page:

| Render | Nets closed | Regressions |
|---|---|---|
| first | 32 / 50 | 4 |
| second | 28 / 50 | 11 (implied) |
| third | 31 / 50 | 7 |

None of those was a bug in the page. All three were true of the bytes on disk at that moment, and the
page said so nowhere, so a reader had no way to know they were in-flight.

The fix is one line of output plus the discipline behind it:

```
SNAPSHOT, read at render time: preview-model.json a2778a8e707f… (03:19:12) ·
respread-validation.json 73160ce92b19… (03:37:44) · bank4-baseline-route-test.json 04ffc569ac02… (03:17:40) ·
bank4-route-test.json 72c62b1e1509… (03:39:26). A rewrites these artefacts while it runs, so re-render
after its current run finishes before treating any number here as final.
```

- Hash **and** mtime per input, printed on the artifact itself, not in your chat message.
- Say which numbers are **structural** — the shape mismatch and the repeat arithmetic here survived
  every re-render — and which are in-flight.
- If the page's own test asserts counts, remember it will pass on a half-written file too.

## 3. Verdict shape: four false claims beside three honest limits

The page's purpose was to make a parallel agent's work checkable. Its claims, re-read per net from the
agent's own two route-test files:

| Verdict | Claim | Truth |
|---|---|---|
| **FALSE** | "32 vs 28 nets close, 0 regressions" | 8 newly closed against **4 regressed** (`IO14_RX`, `IO16_EN`, `IO16_RX`, `VIO_REF4`) |
| **FALSE** | "69 parts, 0 placement failures at any anchor" | validation recorded `placed 64`, `failed [U54, R90, R94, R101]` |
| **FALSE** | "bank 4 spread into the marked area" | used a 48.3 mm band, not the reviewer's 20.2 mm loop |
| **FALSE** | a page reviewing the spread | its `variant` select defaulted to `old (grouped)` |
| honest limit | "3 of the 8 baseline opens closed; 3 remain" | accurate |
| honest limit | net DRC delta | reported `not_verified` — no fresh DRC for the spread |
| honest limit | propagation to banks 1–3 | correctly blocked; one bank is not evidence for four |

Why the separation matters: the same agent **found a real bug in its own instrument** that session (a
legality gate compared a moved pad against pads on the *opposite board face*, rejecting even a
zero-displacement move). An agent that corrects itself deserves its accurate, unflattering statements
recorded as accurate — otherwise the page reads as blanket distrust and the reader stops weighing rows
individually.

Practical shape, per row: `severity | the claim in the agent's own words | what the evidence says |
where it was published | the artefact that checks it`. Colour the severity, put the counts in badges,
and keep the agent's own measured note quoted verbatim at the foot so nothing is paraphrased.
