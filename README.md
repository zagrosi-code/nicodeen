# Pictures for nicodeen's README

The moving header of [nicodeen's README](https://github.com/zagrosi-code/nicodeen#readme) and its dark and phone pictures.
They stand at `refs/readme/media`, beside the branches: a clone does not download them, and neither does installing nicodeen.

The orange tags tell the time in one recorded run: asked at 0:00, plan begun at 0:10, sealed tests written from 1:19 and
sealed at 3:44, code changed at 4:31, the finding at 5:58, the sealed tests run at 8:30, done at 10:05.

The README shows these files by the short name of the last commit here. To change one:

```bash
git fetch origin refs/readme/media
git switch --detach FETCH_HEAD
# change the picture and commit it
git push origin HEAD:refs/readme/media
```

Then put the new commit's short name into the addresses in the README, on `main`.
