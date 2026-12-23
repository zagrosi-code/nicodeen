# Stress an entrance and compare six briefs

Run `design stress PAGE` through the helper on a local page or trusted preview. It installs the observer before application scripts, scrolls at DOM readiness and reverses twice. It throttles CPU fourfold, adds 240 ms latency and caps download throughput at 256,000 bytes per second, including images. It begins a smooth scroll, changes from 390 to 820 pixels wide and interrupts the movement.

Check the time, viewport, scroll position, running animation count and pending images for each frame. An empty count means that condition was not observed. A short page might never scroll. Reproduce reported text intersections in a browser. Intentional overlaps, clipping and layered text need human judgement. Run the normal settled check too.

## Same designer, different clients

Build one page independently for each brief. Give each the same time allowance and real content. Keep the other results out of the creator's context.

1. **Luxury editorial**. An atelier launches a winter collection. Let the reader explore the material and book a fitting.
2. **Playful consumer**. A bike club needs a first-ride sign-up. Let someone find a pace group and a meeting place.
3. **Dense enterprise**. A dispatcher must spot exceptions in 60 deliveries, inspect one and reassign it.
4. **Photography**. A documentary archive asks visitors to browse a sequence and inspect its contact sheets.
5. **Light minimalism**. A gallery needs directions, accessible opening times and one ticket action.
6. **Experimental typography**. A poetry festival wants its programme to express the rhythm of a live reading. Every event still needs a readable time.

Pass those six URLs or files, in order, to `design diversity`. It compares all 15 pairs using the rendered opening viewport at 1440 px, a 12 by 9 pixel colour sample and eight layout and typography cues. Mean absolute channel distance up to 8% and at most two different cues flag pairs worth comparing. These starting thresholds are heuristics. Inspect motion, smaller screens, usability and art direction separately.

Show reviewers the actual pages without author or model labels. Ask which result best serves its brief and why. Record their choice with `--prefer` and one of `editorial`, `playful`, `enterprise`, `photography`, `minimal` or `typography`. Leave it empty if nobody has chosen.
