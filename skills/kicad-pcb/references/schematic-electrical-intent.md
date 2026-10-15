# Schematic electrical intent and ERC

Connectivity is not intent. An export can match the netlist exactly and still be wrong to KiCad,
because a pin that is genuinely unused, a supply that is genuinely driven, and a wire that is
genuinely a stub are three things a netlist cannot say. ERC reads the declarations. This file is
what to check before believing an electrically matching sheet is finished. Board-independent.

## A matching netlist is not a declared intent

An export whose connectivity matches can still lack KiCad's no-connect and supply-source
declarations. Closing that gap means **reviewing each pin against the source circuit and the
manufacturer's guidance** — never marking every failing pin no-connect automatically, and never
declaring power where no source exists. A regulator output gets its proper electrical type.

**Do not alter severity tables or exclusions to change the outcome.** Reclassifying a finding is
the same failure as relaxing a rule, wearing a different hat.

Measured on a real board: the accepted export added a set of individually reviewed no-connect
markers, a smaller number of explicit sources and one pin-type correction, and it finished with
zero ERC findings. Those counts are evidence that a review happened — they are not a target to
reach, and a larger number of markers is not a better result.

## An ERC item's position is not its disconnected end

**The position ERC reports for a wire item is not necessarily the end that is disconnected.**
Measured on a real board: deleting a wire that looked like a dangling stub split two real nets,
because the connected part of that wire was reached through a label rather than by its geometry.

Retain the connected part through its label and **trim only the free tail**, then re-check the
other wires, junctions, labels and pin landings that touched it. Compare the complete physical net
partitions before and after: a partition that *changed* is the defect, and a partition count that
merely stayed similar is not evidence that nothing moved.

**Neither a lower error count nor a no-connect marker proves physical intent.** A cleanup that
removes findings without preserving the partitions has replaced a visible problem with an
invisible one.
