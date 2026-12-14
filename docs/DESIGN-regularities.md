# Design: a world with regularities to find

Status: **built** (2026-12-14), releases 1 and 2 below. From the roadmap's "Ideas, 2026-12-13".

## Why
Discovery existed only inside a project (a plan's hidden facts, found by experiment). The world itself had nothing to find out: the
tide in Pip's world was a picture, and in Ashfall nothing about the land could be learned by watching it. Yet the agents kept reaching
for it. Oriel starts with a tide book and four neighbours were converging on a marsh survey ("I wish I could measure the seaward mud
... so my counts can be trusted in her tide book"); since 0.64 they can write a count in the book, and there was still nothing true
to count.

What was missing is small: a way for the world to hold a fact that changes by a rule nobody is told, and a way to look at it.
Everything else is already there. A writable thing keeps the record (DESIGN-logbooks.md), a calendar entry brings the agent back at
the same hour (DESIGN-calendar.md), a precedent or a belief is where a rule the agent worked out ends up, and a second agent can
read the book.

## What the engine adds (it names no feature)
1. **A module may give a carried thing a use.** A manifest may list `uses`: the names of items (8 at most) that it answers for.
   `use_item` on a carried item with one of those names, with no `write`, asks that module (`on_action`, action `use`, args `{item,
   purpose, expect}`) and gives its reply as the tool's answer. An item no live module answers for is used as before. This is the same
   general tool the agent already reaches for ("use the tide staff to read the water"); there is no `observe` or `measure` tool.
   A wasteland's counter, a station's scanner and a tide staff all fit it.
2. **A reading may be predicted.** `use_item` takes an optional `expect` (a word or two: what the agent thinks it will show), handed
   to the module. A module's event may settle an expectation of a new kind, `reading`, beside `session`, `step` and `experiment`
   (DESIGN-expectations.md): what was expected, what it showed, how far apart, and whether that is a surprise. The engine stores it
   and counts it with the rest; it is not part of the craft calibration, which is about work.

The engine holds no tide, no cycle and no instrument. What is hidden, how it moves and what a reading says are the module's.

## The shipped module: `signs` (policy, and data)
`std:signs` is one module that runs whatever regularities a world's data describes. A module's params are plain values and short
lists of them, so each sign is one line of `params.signs` (8 at most), and `params.uses` names the carried things (the manifest says
`"uses": "params"`: the world's data names them, since a shipped module can't know a world's nouns):

```
"the tide; with tide staff; at Oriel Vantosh's home, net loft; shows very low, low, half, high, very high; every 12.4 hours from 3; off 0.1"
"the birds on the flats; with field glasses; at Oriel Vantosh's home; shows none, a few, many; against the tide by 1 hours"
```

| Clause | Meaning |
|---|---|
| the first | what it is, as a reading names it |
| `with <item>` | the carried thing that shows it |
| `at <place>, <place>` | where it can be read (place keys); left out, anywhere |
| `shows <lowest>, ..., <highest>` | the words a reading can be (2 to 7) |
| `every <n> hours from <phase>` | a plain cycle: lowest at the phase, highest half a period later |
| `after <sign> by <n> hours` | instead of a cycle: it follows another sign, that far behind (`against`: the other way up) |
| `off <0 to 0.3>` | how often a reading is one level off, the same for everyone who reads within the hour |

A line that doesn't parse is left out (a pack's check should catch it: `tests/test_signs.py` reads both packs' lines).

A reading says only what is seen: "At home, your tide staff shows the tide: low." It is logged as an `observed` event (public:
the thing used, the place, what it showed), and if the agent said what it expected, the event settles that. Asked somewhere the sign can't be
read, it says so. An `expect` that isn't one of the sign's words is answered with the words it can be, and nothing is settled.

Nothing tells the agent the period, that one sign follows another, or that readings are sometimes off. Those are what there is to
find: by reading at different hours, writing the readings down, and predicting the next one.

## Two worlds (the rule: two real users first)
- **Pip's world.** *The tide* (a 12.4-hour cycle, five levels, now and then a reading one off), read with a tide staff that Oriel
  and Lio start with, at Oriel's cottage on the marsh or Lio's loft by the harbour; *the birds on the flats* (three levels), read
  from Oriel's with field glasses that Tansy starts with, which follow the tide upside down an hour behind (they feed when the mud is
  bare). Oriel's tide book is where it gets written, and Tansy has to walk over to see the birds at all.
- **Ashfall.** *The dust on the wind* (a 31-hour cycle, four levels), read anywhere with a wind rag; *the reservoir* (a seven-day
  cycle, three levels), read at the village or the stillroom with a notched stick. Both are in everyone's starting belongings.
  Marta's gate log and Wren's slate are where it gets written. Proved in the Ashfall day's file (`tests/test_ashfall.py`).

The two use it differently: one world's signs are tied to places and to each other, the other's main sign is read anywhere and
matters to when it is safe to go out (a later release may let `raids` and `gathering` read a sign; nothing does yet).

## Releases
1. The engine's two hooks (`uses`; `expect` on `use_item` and the `reading` expectation).
2. `std:signs`, the two packs' signs and instruments, a guide chunk in each world.

Not built, and worth doing only once agents are seen reading:
3. A sign other modules can read (`publish`), so the birds decide what gathering finds on the flats and the dust what an outing costs.
4. A sign a happening can disturb (a storm surge), so a broken pattern is itself something to notice.
5. Showing a sign's readings on the dashboard as a small chart, from the `observed` events.

## Decisions for the owner
- **The instruments are starting items.** Existing worlds only get them when a pack's starting items are next applied; in a running
  world, give one with the owner's tools or let the market sell it.
- **Noise is on (0.1) for the tide and off elsewhere.** Without any, three readings give the rule away; with too much there is no
  rule to find.
