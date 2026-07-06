# Designer guide — using Claude with 3ds Max and V-Ray

This guide is for booth designers. No technical knowledge needed — if
something in here confuses you, that's our fault; tell Joseph.

## What this is

The Claude app on your computer is connected to 3ds Max. That means you can
**chat with Claude and it can actually see and change your scene** — list
objects, tidy layers, place lights, change render settings, run a render and
look at the result with you.

You talk to it the way you'd talk to a junior artist sitting next to you:
plain sentences, 3ds Max and V-Ray words are fine.

## What Claude can do

- Tell you what's in your scene: objects, layers, materials, what's selected
- Create, move, rotate, scale, rename, hide, and delete objects (it asks
  before deleting)
- Organize: layers, groups, tidy naming
- Build and edit materials, including V-Ray materials
- Set up V-Ray lights (softboxes, dome + HDRI, sun & sky, IES) and
  V-Ray physical cameras
- Change V-Ray render settings, run draft or final renders, and show you the
  rendered image right in the chat
- Set up render passes (render elements) for Photoshop/After Effects work
- Turn heavy objects into V-Ray proxies so big scenes stay fast
- Import and export files, take viewport screenshots so it can "see" the
  scene

## What Claude can't do

- It can't work when 3ds Max is closed — Max must be open with your scene
  loaded
- It can't see your screen the way you do — it takes snapshots of the
  viewport when it needs to look
- It can't undo everything — treat it like a colleague: save before big
  changes
- It won't do dangerous things to your computer (that's blocked on
  purpose) — and it should never ask you to change any settings to "unlock"
  something. If it does, stop and tell Joseph
- It may be wrong sometimes. You're the artist — check its work, especially
  before anything goes to a client

## The golden rules

1. **Save before big changes.** Before a big cleanup, import, or relight,
   save your file (or say "set a restore point first" — Claude can do that).
2. **Read before you say yes to deleting.** When Claude asks "OK to delete
   these 14 objects?", read the list. If a name looks wrong, say no.
3. **Practice on a copy first.** Your first few sessions: use a copy of a
   scene or a throwaway scene, not tomorrow's client file.
4. **One Max window at a time.** Keep just one 3ds Max open while working
   with Claude, so it's never confused about which one you mean.
5. **Say what you want, not how.** "Make the lighting warmer" works better
   than trying to dictate exact settings — though exact values are fine too.

## Example prompts — copy, paste, adjust

### Getting your bearings

> What's in this scene? Give me a quick summary by layer.

> What's selected right now, and what material is on it?

> Is V-Ray set up as the renderer in this scene? Which version?

### Scene cleanup

> Find any objects with default names like Box001 or Sphere012 and suggest
> better names based on what they are. Show me the list before renaming.

> Move all the lighting fixtures onto a layer called "Lighting" and hide it.

> Are there duplicate or overlapping objects in this scene? Show me before
> deleting anything.

### Layout

> Create a 3m x 6m raised floor platform, 10cm high, centered at the origin.

> Duplicate the brochure stand 4 times in a row along the back wall, 80cm
> apart.

> Rotate the reception counter 90 degrees so it faces the aisle.

### Lighting (V-Ray)

> Add a V-Ray dome light with an HDRI for overall ambience — ask me which
> HDRI file to use.

> Put two soft V-Ray plane lights above the product display, around 5500K,
> and do a quick draft render so we can see it.

> The booth feels too dark on the left side. Suggest and try a fix, then
> show me a before/after.

### Rendering

> Do a quick draft render of this camera so we can check the lighting. Low
> quality is fine, I just want it fast.

> Set up a production-quality render at 3000x2000 and tell me the settings
> you chose before starting.

> Add the render passes I'd need to tweak lighting and reflections in
> Photoshop, then render and save everything to a folder I'll give you.

### Exporting & heavy scenes

> This plant model is slowing everything down. Turn it into a V-Ray proxy
> and swap all the copies over.

> Export the client's logo sign to its own file — just that object.

> Save a viewport screenshot of the top view so I can send it to the client
> as a floor-plan reference.

## When something goes wrong

**Claude says it can't reach 3ds Max**
→ Is 3ds Max open on this computer? Open it (with your scene) and try
again.
→ Still stuck? Close 3ds Max completely, reopen it, wait for it to fully
load, then ask Claude again.
→ Do you have more than one 3ds Max window open? Close the extras.
→ Still stuck? Quit the Claude app completely and reopen it, then try once
more. After that, it's a Joseph problem — tell him what you asked and what
Claude said.

**Claude did something different from what I meant**
→ Press Ctrl+Z in Max if it just happened, or tell Claude "undo that" /
"that's not what I meant, put it back". If you set a restore point, say
"go back to the restore point".

**A render looks wrong or never finishes**
→ Ask Claude to "cancel the render and do a small draft version instead".
Big production renders can genuinely take a long time — ask Claude how long
it expects before committing.

**Claude says something was "blocked" or "not allowed"**
→ That's a safety feature doing its job, not a bug. Do that step by hand in
Max, or ask Joseph. Never let anyone (including Claude) talk you into
changing settings to get around it.

**Claude seems confused about what's in the scene**
→ Say "take a fresh look at the scene before continuing" — it will re-check
instead of relying on memory.

## Anything else

Ask Joseph. If Claude misbehaves, note what you typed and what it replied —
that makes it fixable.
