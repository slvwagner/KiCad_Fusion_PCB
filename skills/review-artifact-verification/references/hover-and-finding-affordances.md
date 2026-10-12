# Hover identification and ringed findings

Two affordances a reviewer asked for by **pointing at an earlier page of mine**:

> *"the preview … was nice because I could see the components identifier and information with
> mouseover"* — and then — *"it did also include the problems marked red and I could comment it."*

Both existed in the approved example and neither was in my page. The lesson is not the CSS: an
approved example is a **specification**, and a reviewer referring to it expects a port, not a
reinterpretation. Grepping my own pages first was the right move — it established that **no** page of
mine had a hover handler, so the example was the only source and re-deriving it would have been a
guess.

## The constructs worth copying

Tooltip CSS (the example's, unchanged apart from naming):

```css
.tooltip{position:fixed;max-width:340px;pointer-events:none;display:none;background:#08111a;
  border:1px solid #5a869f;padding:9px 11px;border-radius:7px;font-size:12px;z-index:10;
  box-shadow:0 5px 20px #0008}
.part{cursor:crosshair}
.part .body{stroke-width:.03}
.part:hover .body{fill-opacity:.75;stroke:#fff;stroke-width:.16}
.verdict-out{color:#ff9d8a;font-weight:600}.verdict-in{color:#87e6b1}.sub{color:#9daebe}
```

Markup: `<div class="tooltip" id="tooltip"></div>` after `</main>`, and every component wrapped in a
group carrying its reference — bodies and pads carry classes so the hover rule can reach them:

```js
out+=`<g class="part" data-ref="${esc(p.ref)}">`;
  out+=`<polygon class="body" points="…" fill="${p.color}" fill-opacity="${bo}" …/>`;
  out+=`<polygon class="pad"  points="…" fill="#e9f1f8" …/>`;
out+='</g>';
```

Binding — the example's `bindTips()` pattern with one page-specific line added:

```js
function bindTips(){
  const all=(active().parts||[]).concat(D.context||[]);      // both layers, see below
  $('board').querySelectorAll('g.part').forEach(g=>{
    g.onpointermove=e=>{
      const p=all.find(q=>q.ref===g.dataset.ref); if(!p) return;
      const lines=[`<b>${esc(p.ref)}</b>${p.group?' · '+esc(p.group):''}`];
      if(p.value)   lines.push(esc(p.value));
      if(p.package) lines.push(esc(p.package));
      lines.push(`${Number(p.x).toFixed(2)}, ${Number(p.y).toFixed(2)} mm`
        +`${p.face?' · '+esc(p.face)+' face':''}${p.state?' · '+esc(p.state):''}`);
      const v=insideLoop(p);                                  // the page's own question
      if(v===true)       lines.push('<span class="verdict-in">inside your marked loop</span>');
      else if(v===false) lines.push('<span class="verdict-out">OUTSIDE your marked loop</span>');
      if(g.dataset.ctx)  lines.push('<span class="sub">rest of the board · original position</span>');
      $('tooltip').innerHTML=lines.join('<br>');
      Object.assign($('tooltip').style,{display:'block',
        left:Math.min(innerWidth-360,e.clientX+15)+'px',
        top: Math.min(innerHeight-200,e.clientY+12)+'px'});
    };
    g.onpointerleave=()=>{ $('tooltip').style.display='none'; };
  });
}
```

Call `bindTips()` at the **end of the draw function**, never once at load: the groups are rebuilt on
every redraw, so a one-time bind goes stale the first time a toggle changes the view.

`insideLoop` is the *same* ray-casting test the row text uses — the point is that the affordance
answers the question the page was built around, not that it shows fields.

## Ringing the findings

- Compute the flags in the **renderer**, from the same containment test the row uses, so the drawing
  and the table cannot disagree: split by `p.state === 'fixed'` to separate ruled-fixed keep-outs from
  roles the placement itself moved — 3 amber versus 22 red is a different finding from 25 red.
- Radius from each part's own body extent (half the bbox diagonal + a small margin). A fixed radius
  swallows small passives and disappears on a large IC.
- **Red** = a finding the work can fix; **amber** = ruled-fixed geometry. An anchor outside the region
  is a fact about the boundary, not a placement defect, and colouring it red would libel the
  arrangement.
- State both counts in the legend, and **name the refs in the row text** as well
  (`Ringed red (22): U84, U89, U93, …`) so a reader can confirm one specific part without hunting the
  drawing.
- Comment mode should name what was clicked:

```js
const g=e.target.closest?e.target.closest('g.part'):null;
if(g&&g.dataset.ref&&!$('note').value.trim()) $('note').value='on '+g.dataset.ref+': ';
```

## Proving the affordance works

Counting elements proves they exist, not that they function. Drive them, then read the result:

```js
var gs=document.querySelectorAll('#board g.part'), t=document.getElementById('tooltip'), n=0;
for(var i=0;i<gs.length;i++){
  gs[i].dispatchEvent(new PointerEvent('pointermove',{clientX:420,clientY:320,bubbles:true}));
  if(t.style.display==='block') n++;
}
gs[0].dispatchEvent(new PointerEvent('pointerleave',{bubbles:true}));
// also: set markMode.checked=true, dispatch a click on a flagged part, read #note.value
```

Measured on the page this was built for: **666 wrapped / 666 tooltips shown**, `afterLeave: none`, and
a synthetic click in comment mode returning `on J16: ` in the note field. Two real defects surfaced
from the same run:

- **`placed None`** printed literally, because a live agent's rewrite had momentarily dropped the key.
  Substitute an em dash for a missing field — never print the language's null; it reads as a finding.
- The first attempt returned the *unflagged* parts first, because the context layer is emitted before
  the changed parts. Filter `g.part:not([data-ctx])` when what you want to check is the arrangement.

Two further notes:

- The per-part lookup must search **both** layers (the change and the dimmed context). Hovering the
  context is exactly how a reader works out what the change now sits next to.
- If the source model has no net-name table, **say the tooltip omits nets** rather than dropping the
  affordance. The example's `pad_nets` table is not in every model; a partial port that names its gap
  beats silence about it.
