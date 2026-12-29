# Design notes: why the review loop is built this way

Moved from the README.

## Design notes

- **The gate cannot be weakened by the PR it grades.** The protected-path guard, the secret scanner
  and the report script are checked out from this repository at `tooling-ref`, never from the
  pull request.
- **The agents never hold write power.** They get read-mostly tokens, and neither can run
  repository code. The responder's commits travel as a git bundle to a separate job that holds no
  agent, verifies the bundle, runs the guard and the secret scan, and pushes without force.
- **A PR cannot edit its own reviewer.** The reviewer and responder prompts are taken from
  `origin/<base-branch>` ([`scripts/fetch-agent-prompt.sh`](../scripts/fetch-agent-prompt.sh)),
  validated (regular file, text, at most 100 KB, starts with a `---` front-matter line) and copied
  to a runner temp folder that the agent follows. A change to `code-reviewer.md` takes effect for
  the PRs after the one that merges it. *First adoption:* when the file does not exist on the base
  yet (the PR that adds the loop), the review falls back to the generic template in
  [`examples/`](../examples) from the pinned tooling checkout, with a visible warning and a line in the
  step summary. That template is not controlled by the PR, so this does not let a PR pick its own
  reviewer. Failing closed instead would leave the adoption PR red with nothing to fix, and the
  review is advisory next to the required checks. A file that exists on the base but is invalid is
  an error, never silently replaced. Merge your own prompt files first to get your own rules.
- **The push job verifies, then pushes.** All checks on the agent's bundle live in one script,
  [`scripts/verify-fix-bundle.sh`](../scripts/verify-fix-bundle.sh): size cap, bundle integrity, the
  reviewed commit, ancestry, a 20-commit cap, the guard on the net diff and on every commit, and the
  secret scan, all in a fresh repository. It runs before any token is minted; the workflow keeps only
  token minting, the call and the final non-force `git push`. It is tested with real bundles
  (`tests/test_verify_fix_bundle.py`).
- **Default-deny guard.** [`scripts/protected-paths.sh`](../scripts/protected-paths.sh) allows only
  source, test and documentation paths; scripts, workflows, Dockerfiles, compose files, configs,
  dependency manifests and agent instructions are always refused.
- **Every commit is judged, not just the net change.** [`scripts/guard-commits.sh`](../scripts/guard-commits.sh)
  checks each responder commit against the guard and refuses merge commits, so a protected file
  changed in one commit and put back in the next cannot reach history on a merge or rebase.
- **Merging while the review is pending.** If your repository auto-merges ready PRs, make the review
  gate part of the required check (for example, call this workflow as a job of your main CI workflow
  and add it to the aggregate job's `needs`; a skipped review then counts as a pass, which is also the
  rollback). Keep `edited` in the caller's `types` (see `examples/caller.yml`): a stacked PR that GitHub
  retargets to the base branch fires only `edited`, and without a run on it the green status from the
  skipped run would let it merge unreviewed. A required status that is never posted blocks every PR.
- **One secret per fetch.** Each secret is fetched by name so an agent's environment holds only what
  it needs. The Infisical action is pinned by commit SHA to a version that honours `secret-name`.
