# Signal groups route as bundles

A designer routes "the encoder lines from the connector to the receiver", not
twelve separate nets. A net-by-net router lets every net take its own path,
and the group sprawls across the board: legal, but nothing a designer would
keep. Find the groups first, route each one as a parallel bundle, then let the
general routers fill in around the protected bundles. Board-independent.

Found here: on a two-layer board, four connector orders for a push-and-shove
router and two general-router profiles all left the encoder groups scattered,
with hundreds of millimetres of excess length. The reference hand route ran each
group as tight parallel tracks on one face. Routing the groups as bundles first
took the board from 32 opens to 27. With the general passes run around the bundles
it reached 1, and the copper looked like the hand route.

## Find the groups from connectivity, never from names

**A group is a set of nets that join the same set of components.** That needs
no net names: `A0..A15` and `ENC_A+/ENC_A-` are found the same way. Names only
*order* a group; they never form one.

- Leave out the poured nets (the return planes) and the profile's power nets.
- **A net that touches many components is distribution, not a bus member**
  (a supply rail, a reset line). On a board whose pours were stripped, the
  ground net would otherwise look like one more signal.
- **See through series parts.** A bus that passes through series resistors has
  a different component set on every net, so no group forms at all. A two-pad
  part on two signal nets counts as series only when its two sides lead to
  different components and at least one side reaches a part that is not itself
  two-pad. A two-pin connector that carries two signals to one device looks
  identical otherwise.

```bash
python -m kicad_fusion.autoroute.groups <board> [profile.json] [--through-series]
```

## Route the bundle as one wide track

1. **Trunk ends just outside each component's pad field**, using the real pad
   outlines, not pad centres. A connector land can be several millimetres long,
   and a box of centres puts the trunk end on the lands.
2. **Search one fat track** whose width is the whole bundle,
   `n × (track width + clearance)`, on one layer. Every line offset from its
   centreline then keeps the rules the fat track kept.
3. **Put the trunk on a face every pin of the group reaches.** A bundle on the
   other face needs a via per fanout between lines one pitch apart, and that
   does not fit. Reach comes before length and before a prettier exit. A plane
   layer is never a trunk layer (see [routing practice](routing-practice.md)).
4. **Offset the centreline into parallel lines at 0/45/90 degrees.** Lay all
   the lines first and the fanouts after. A fanout written before its
   neighbours' lines walls them off.

## Leave the pins the way a designer does

Two exits, told apart by how the pins spread against the trunk's first leg:

- **Square exit:** the bundle leaves at right angles to the pin row, with room
  for the fanouts to converge at 45 degrees from pin pitch to bundle pitch.
  Use it only when that convergence funnel is empty. A second connector row
  inside the funnel kills every fanout through it.
- **Staircase:** when there is no room to leave square, the bundle runs
  alongside the row. The pin furthest along the direction of travel takes the
  line nearest the row, the next pin the next line out, and every line starts
  under its own pin. No fanout crosses another line. This is the hand-routed
  form.

**The far row of a two-row header needs a hop.** Its fanout crosses the near
row on the other face and drops back with a via, as the hand route does. A
second, wider fanout search with time for a via reaches some of these pins. The
rest fall to the general routers, routed around the bundle.

## Judge it like any pass

Write a net only when its line and both fanouts succeed, and judge the whole
group with the gate: opens strictly fall, non-silk DRC holds. Then **look at
it** ([see the route](see-the-route.md)). The bundle router writes a
lines-only board beside each group, so a failed fanout can be seen, not guessed.

```bash
python -m kicad_fusion.autoroute.bundle <board> <profile.json> <work> <out_board>
# <work>/bundle.json: per group, trunk tries, exits, offsets, written, failed
# <work>/group-NN/lines/: the lines before fanouts, for rendering
```

`kfr route-board` runs the bundle pass first. A profile can turn it off with
`"bundle": false`.
