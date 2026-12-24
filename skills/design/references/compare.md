# What a change did to every screen

Run it on any change that people can see, above all one to a style, a token or a component that screens share. It opens each page as it was when the
branch started and as it is now, at 390, 820 and 1440 pixels, holds both still, and names what grew, moved, changed colour or words, came or went.

```bash
python3 "{plugin_root}/scripts/zagrosi_skills.py" --pretty design compare
```

It takes the pages you name, or else the screens and states of `design.json`, or else the HTML pages Git keeps, edited ones first. Then add what fits:

| The project | Add |
| --- | --- |
| needs its own server | `--serve "npm run dev -- --port {port}"`, which runs in a copy of each version |
| runs somewhere in both versions | `--before ADDRESS --after ADDRESS` |
| is compared with something else | `--before` with a Git revision or a folder |

Both copies talk to the services the project's settings name. If those hold real data, ask first.

## Act on the answer

1. **Wrong now, and not before:** a page that runs past its edge, an error in the console, a screen that no longer opens. Fix it; the command fails until then.
2. **Outside the pages that were edited:** screens that changed though nobody touched them. For each, decide whether the user asked for it. If not, narrow the
   change to where it was meant, and compare again. If you can't tell, show it to them.
3. **As a result:** what only moved because something else grew. It needs no work, unless it left the first screen.
4. **Different on each visit, so not compared:** say so to the user. It is unchecked, not unchanged.
5. **Nothing changed** says what was looked at. If something should have, read which pages load none of the changed files, and name the right page, state or width.

`--meant` makes it a check: name each screen or CSS selector that should change, or `nothing`, and any other change ends with exit code 1. Code 2 means that a name
or an option was wrong, 126 that the browser or the server failed: neither says anything about the screens.

Hover, focus and print styles are not compared, nor is Safari. For how a changed screen looks, use `design look` and `design check`.

## Show it

`--out FOLDER` writes `index.html`, where a person sees each changed screen before and now, and `pull-request.md` with its pictures. Keep the folder out of the
commit. The last line of the answer is the `gh` command that posts text and pictures as a comment, with GitHub CLI 2.99 or newer. Run it only when
the user asked for that or says yes. To put them in the description instead, add the text to your draft and give `gh pr create` the same `--attach` options.
