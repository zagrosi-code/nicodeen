# Pictures for nicodeen's README

The moving header of [nicodeen's README](https://github.com/zagrosi-code/nicodeen#readme) and its dark and phone pictures.
They stand at `refs/readme/media`, beside the branches: a clone does not download them, and neither does installing nicodeen.

The README shows these files by the short name of the last commit here. To change one:

```bash
git fetch origin refs/readme/media
git switch --detach FETCH_HEAD
# change the picture and commit it
git push origin HEAD:refs/readme/media
```

Then put the new commit's short name into the addresses in the README, on `main`.
