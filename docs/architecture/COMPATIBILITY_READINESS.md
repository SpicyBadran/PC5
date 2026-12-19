# Compatibility readiness, one dimension at a time

| | |
|---|---|
| Question | how close is PC5 to running genuine PS5 system software, asked separately for each thing that has to be true, so that a success in one column cannot be read as a success in another? |
| Machine-readable form | [`COMPATIBILITY_READINESS.json`](COMPATIBILITY_READINESS.json) — the authority for this page; the prose below explains its rules and duplicates none of its data |
| Enforced by | `PupContainerGateTests`, `CompatibilityReadinessGateTests` and `CeilingTests` in [`../tests/test_pc5_app_structure.py`](../../tests/test_pc5_app_structure.py) |
| Ceiling owner | [`../../tools/app_evidence.py`](../../tools/app_evidence.py) writes the ceiling into every hosted record; this matrix mirrors it and is checked against it, so there is one owner and one copy |
| Related | [`../playstation/BOOT_FEASIBILITY.md`](../playstation/BOOT_FEASIBILITY.md), [`PS5_PLATFORM_CONTRACT.md`](PS5_PLATFORM_CONTRACT.md), [`../research/PUP_FORMAT_FINDINGS.md`](../research/PUP_FORMAT_FINDINGS.md), [`../PRODUCT_VISION.md`](../PRODUCT_VISION.md) |

## 1. Why a matrix instead of a percentage

PC5 already publishes a completion figure, and the figure is honest because it is arithmetic over
milestones and evidence records. A *compatibility* percentage would not be honest, for one structural
reason: the ten dimensions here are not stages of one pipeline. `storage` can be genuinely met — the ISO
writer and reader are real, tested, and complete for PC5's own format — while `genuine_execution` is
empty, and averaging the two produces a number that describes nothing in the world. Averaging them
*downward* is worse, because it implies the storage work is provisional when it is finished.

So this file has no total. It has rows, and each row carries four things that a reader can check: what
the dimension asserts, what its acceptance criteria are, which paths hold the evidence, and what the next
dependency is. A dimension without an evidence path or a next dependency is rejected by the gate,
because that is the shape a claim takes when it has outgrown its measurement.

## 2. The inferences this file exists to block

The JSON's `forbidden_inferences` list is the load-bearing half. Twelve pairs, each of the form *thing
that is true* → *thing it does not establish*. They are data rather than prose for a reason: the
pressure under a blocked milestone is not that someone invents a result, it is that someone writes a
sentence that quietly carries one dimension's status into another — "the package verified, so the
container is understood", "the suite is green on both hosts, so the ceiling should rise". Each pair is
drawn from a claim this project actually had to retract, in a previous campaign's wording.

`ready_to_boot` is present with `"derivation": "none"` rather than absent. The absence of a field is
indistinguishable from the presence of a field nobody filled in, and the interesting failure mode is a
future contributor writing the derivation. The field's own text says what may change it, and the gate
asserts the value stays false.

## 3. What Campaign 29 changed here, and what it did not

`pup_verification` moved from *unmet* to *partially met with a named blocker*: the pointer is identified
as a pointer, the store attests the payload's existence and size through a differential measurement, and
the checkout still holds zero payload bytes. `format_understanding` moved to *met-for-what-is-documentable*,
which is a limit and not a boast: both disputed layouts are probed, the ciphertext case is reported as
ciphertext, and the refusals are mutation-proved.

`architecture_research`, `cpu`, `gpu`, `memory` and `genuine_execution` did not move at all, and the
reason for the last three is the same in each: the property in question is a property of code inside an
encrypted container, which PC5 neither decrypts nor imputes.

## 4. Reading the states

| State | Means |
|---|---|
| `met` | every acceptance criterion has an evidence path a reader can open today |
| `met-for-what-is-documentable` | the dimension is complete up to a boundary that the sources, not PC5's tooling, impose; the boundary is named |
| `partially-met` | some criteria hold; the failing criterion and its next dependency are both named |
| `in-progress` | work exists and is green; criteria remain unmet, and no ceiling benefit is claimed |
| `not-proven` | nothing in the tree speaks to this dimension about the *genuine* software, whatever it says about PC5's own |

`met-on-hosted-runners` is deliberately narrow: it means the run happened, on GitHub's Windows and Linux
hosts, at a recorded head sha, and that the record states its own ceiling. It does not mean "on a user's
machine", which PC5 has no data about, and it does not survive a `cancelled` twin — a run that was
cancelled by a later push is recorded as cancelled and says nothing either way.

## What the hosted run added, and what it did not

`d33fff428` is the first head on which `PupContainer.cs` was compiled by anything, and the two workflows split:
`windows app` printed `Failed: 1, Passed: 199, Total: 200` while `build` was green on both triggers, because the
workflow that runs the Python suite had, at that moment, no test that read the C# string. The red was one ceiling
sentence on one branch — `Absent`-because-no-file inheriting a report default written about containers. Two
inferences have to be refused here, in opposite directions: *199 of 200 passed* is not "the reader is correct about
real firmware" (199 of them are statements about synthetic byte layouts, and the one that failed was a warning),
and *the build workflow is green* is not "the other verdict is wrong". Reading a split pair by choosing the greener
half is the single most common way this project's own history overstated itself, which is why both halves are
filed, in the same record, at the same head.

What the pair does establish is narrower and worth having: the reader builds, the cross-language fixture agrees in
both directions on two operating systems, and a defect in a *warning* is caught locally from here on — `CeilingTests`
in the Python suite, and gates that parse the ceiling sentences out of both grammars and compare their values — four bounding a
verdict and four bounding an integrity comparison, eight strings in circulation, and one place for each to be
written.
