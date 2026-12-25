# One designer, six clients

An agent with one habit gives every client the same page. This finds out: it builds six pages for six unlike briefs,
and `python3 tools/six_briefs.py` names the pairs that look alike. Run it from this repository.

Have each page built on its own, with real content and the same time, by an agent that has seen none of the others.

1. **Editorial.** An atelier launches its winter collection. The reader explores the cloth and books a fitting.
2. **Playful.** A bike club wants people on their first ride. They find a group of their pace and where it meets.
3. **Enterprise.** A dispatcher spots what went wrong among 60 deliveries, looks at one and gives it to someone else.
4. **Photography.** A documentary archive has visitors look through a sequence and its contact sheets.
5. **Minimal.** A gallery needs directions, opening times that everyone can read and one way to buy a ticket.
6. **Typography.** The programme of a poetry festival carries the rhythm of a live reading, and every event has a time
   one can read.

Give the tool the six files or addresses in that order. For each of the 15 pairs it compares the first screen of a
laptop: the colours of 12 by 9 coarse pixels, and eight cues, which are the typeface, weight, size, alignment and place
of the headline and the number of pictures and links. A pair counts as `alike` when the colours are at most 8% apart and
no more than two cues differ. Both limits are a guess, so look at the pairs it names, and judge motion, phones and use
yourself.

Then show the pages to people without saying who made them. Ask which one serves its brief best, and why.
