# Writable things, and leaving things at a place

## Why
Agents kept reaching for shared written records and shared places to put things that didn't exist as objects:
- **Ashfall.** Marta keeps the gate log (twenty years of who came and went) and holds notes for people at the gate
  (`worlds/ashfall/personas/marta.md`), but the log was only words in her persona. Hester wanted "a lockable place for my hooks and
  bench so tools don't go missing". Wren wanted a slate.
- **Pip's world.** Oriel starts with a `tide book`, and four agents were converging on a marsh survey around it ("I wish I could
  measure the seaward mud ... so my counts can be trusted in her tide book"); there was no way to put a count in it.
- **Both.** A gift for someone who isn't in had nowhere to wait.

## Writable things (no new tool)
An item whose `attrs` say `{"writable": true}` (pack data: an agent's starting `items` in world.json, or items.json's `start`) holds
**pages** in its attrs: `[{text, by, at}]`, oldest first. Because they live in the item's attrs, they go wherever the item goes: `give`
(`others.hand`), a letter between agents (`enclosed`), left at a place and picked up (below). Two stacks of the same writable thing
that meet (`State.add_item`) keep both sets of pages, in the order they were written.

`use_item` carries it (the general tool, as the owner prefers to a `write_in` tool):
- `use_item(item=..., write="...")` adds an entry signed by the acting agent; only the holder can, since `use_item` finds only what the
  agent carries (to share it, give it or leave it). Entries are cut to `ENTRY_CHARS` (300), and only the newest `PAGES_KEPT` (50) are
  kept; reading says when older pages have worn away.
- `use_item(item=..., purpose="read")` (or "look through", "check"...) shows the newest `PAGES_SHOWN` (10), oldest first, each with who
  wrote it and how long ago.
- An entry about something the writer learned by doing carries that precedent, and a reader takes it in as told
  (DESIGN-precedents.md, "Passing them on").
- Writing in something that isn't writable is refused; another use of a writable tool reminds the agent it can write in it, and the
  belongings line says "(you can write in it; N entries)".

The data: Oriel's `tide book` (Pip's world) is writable; Marta starts with a `gate log` and Wren with a `slate` (Ashfall), each listing
the world's starting things too (an agent's own `items` replace the world's). Tansy's sketchbook stays a drawing book.

A writable thing new to an agent's starting belongings reaches an install that already began, once each
(`State._writable_starters`, meta `writable_start:<name>`): held, it becomes writable (Oriel's tide book); not held, it is given
(Marta's gate log, Wren's slate). Given away later, it doesn't come back.

## Leaving things at a place (`leave`, `pick_up`)
Nothing general carried a drop and a pick-up (`give` needs someone there; a letter takes one thing to one person), so these are two
new tools:
- `leave(item, quantity?, for?)`: the thing goes into the world's file (`left_things`: place, the item as it is, who left it, and who
  it's for) at the place the agent is (not while walking). With `for`, only that person, or the one who left it, can pick it up: that
  is the lock. `for` may name the agent itself, to keep a thing safe somewhere (Hester's hooks).
- `pick_up(item, quantity?)`: takes something left where the agent is (all of it by default); something left for you comes first.
- The perception lists what's left where the agent is (`SHOWN`, 6, then "and N more"), with who left it and who it's for, when the
  agent has `pick_up`.
Both log an event (`left`, `picked_up`). Neither wakes anyone: what's left for someone waits for them to come by.

They are not among the things an exhausted or weak agent can still do (`stakes.WEAK_TOOLS`: recover, talk, think): moving things about
is acting in the world, and nothing about it is urgent. Both are in the default `TOOLS`; a deployment that lists `TOOLS` itself adds
them there.

## Things that belong to a place: fixtures (built 2026-12-14)
A writable thing went wherever its holder went, and a thing left at a place could only be picked up. Nothing stayed put to be used
by whoever came by: a notice board, a log at a gate, a tally of who owes what. A **fixture** is a thing in `left_things` whose attrs
say `fixed`: it belongs to the place.
- **No new tool.** `use_item` on a name the agent doesn't carry (and didn't make) finds the fixture of that name where the agent is
  (`leaving.fixture`; "the notice board" works too) and uses it there (`tools._use_here`): `write` adds an entry signed by the
  writer ("you write on the notice board here"), purpose "read" shows the latest, and the pages stay on it (`leaving.set_attrs`).
  What is carried by the same name comes first. A fixture that isn't writable is just used where it stands; a module that names it
  in `uses` answers for it as for a carried thing (DESIGN-regularities.md).
- **Not carried off.** `pick_up` refuses a fixture ("belongs here; use it where it stands").
- **Where they come from.** The world's data: a start place, or the library, lists `fixtures` in places.json (up to
  `FIXTURES_MOST`, 6, of `{name, description, writable}`), put there once at start (`leaving.fixtures`), so a world that began
  before gets them too. And an agent: `leave(item, stays=true)` leaves a thing of its own to stay, for everyone there (not with
  `for`); only the one who left it can take it back, and it comes back with whatever was written on it.
- **Seen.** The perception lists them apart from what's left to pick up: "Here to use, where it stands (use_item):", with who left
  one and how full a writable one is. Writing on one logs `wrote_here`.
- **With know-how.** An entry about something its writer learned carries it, and whoever reads the board takes it in as told
  (DESIGN-precedents.md, "Passing them on"): a board is where a village's recipes and warnings pile up.
The data: a `notice board` at the library (Pip's world), a `tally board` at the village (Ashfall). Not built: a fixture a module's
place brings, one at an agent's home from the pack's data, and an open invitation posted on one (hosting, ROADMAP).

## Saving seed from a crop the world didn't start with
Found alongside (Pip's peas, grown from pea seeds it came by later): `world.seed_packet_for` knew only the world's starting seed, so
`use_item(item="peas", purpose="scoop seeds ...")` was refused, though the garden's planting error suggests it. The seed now comes
from the agent's own seed of that crop, else the world's starting seed, else a seed the world's finds know by that crop.
