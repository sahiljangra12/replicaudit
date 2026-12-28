# Rollback

Baseline before the upgrade: `6afa0b226b9df522fea722bb751845507bdbb9ea`.

```bash
git switch main && git pull
git revert -m 1 <merge commit>     # keeps history; no force-push
git push
```

GitHub Pages and Netlify redeploy the old version by themselves. For the intake API alone: Netlify, Deploys, choose the previous deploy, "Publish deploy".

Audits made with v2 stay in `audits/`. The old site would show their verdict keys without labels, so keep their folders out of the registry (`python -m replicaudit status ... --set withdrawn`) before a long rollback.

Tested on a copy: after the revert the files are identical to the baseline, the 13 original tests pass and the old site builds. The production switch itself was not tested.
