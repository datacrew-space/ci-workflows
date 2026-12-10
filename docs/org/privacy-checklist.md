# Privacy checklist

Run this before a repository is created in the org. Creating an org repository publishes it, so every
row is done first, and there is no waiver. Words in **bold** are defined in
[`GLOSSARY.md`](../../GLOSSARY.md).

## Record

Open one issue in `ci-workflows` per new repository, titled `Privacy checklist: <name>`. It is public:
report each row by its number, with pass or fail, file paths and denylist entry numbers. The
repository has **passed** when the maintainer comments `passed` with the commit SHA of the tree. A tree
that changes after that comment is checked again.

## Prepare

- `$CIW`: a clone of this repository at the current `main`.
- The tree: a new directory holding the files to publish as **fresh history**, one commit made with a
  GitHub noreply address, no remote.
- The **private-terms denylist**, current, where [`docs/guards.md`](../guards.md) says the scripts
  read it.

## Agent rows

Run rows 1 to 9 from the root of the tree.

| # | Check | Command | Passes when |
|---|---|---|---|
| 1 | Fresh history | `git rev-list --count --all; git remote` | it prints `1` and no remote |
| 2 | Private terms | `bash "$CIW/scripts/check-private-terms.sh" --require --all-history` | exit 0 |
| 3 | Commit identity | `bash "$CIW/scripts/check-commit-identity.sh" --all-history` | exit 0 |
| 4 | Secrets in the tree | `pre-commit run --all-files --config "$CIW/configs/guards-pre-commit.yaml"` | exit 0 |
| 5 | Both guards stay on | `git grep -l 'workflows/guards.yml@' -- .github/workflows && git grep -n 'id: private-terms' -- .pre-commit-config.yaml` | exit 0 |
| 6 | Required files and workflow safety | `uv run --with pyyaml python "$CIW/scripts/check_public_readiness.py" --tree .` | no `FAIL`, apart from the case under the table |
| 7 | Links | command A | every line starts `200`, or names a placeholder |
| 8 | Addresses | command B | every hit is a placeholder (`example.com`, a loopback address) or a vendor's published address |
| 9 | Binary files | `git ls-files --eol \| grep 'i/-text'` | every path is listed on the issue for row 13 |
| 10 | Old history | `bash "$CIW/scripts/scan-history-secrets.sh"`, run in a clone of the old repository with `refs/pull/*` fetched | exit 0, or every hit is settled as under the table. A repository with no old history says so |

Row 6: the check cannot tell where a job that calls a reusable workflow (`uses:`) runs, and reports
`runner-not-github-hosted` for it. Open the called workflow at the pinned commit, confirm the runner it
selects for this caller is GitHub-hosted, and name the job and runner on the issue.

Row 10: settle each hit by commit and file, without printing the value. A real credential has had
**rotation**. A value that never was one (a placeholder in a test, or one a public upstream already
publishes) is named on the issue with the evidence for that.

Command A, links:

```bash
git grep -ohIE 'github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+' | sed -E 's/\.git$//; s/\.+$//' | sort -u |
  while read -r r; do printf '%s %s\n' "$(curl -s -o /dev/null -w '%{http_code}' -L "https://$r")" "$r"; done
```

Command B, email and IPv4 addresses:

```bash
git grep -nIE '[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+\.[A-Za-z]{2,}|(^|[^0-9.])[0-9]{1,3}(\.[0-9]{1,3}){3}([^0-9.]|$)'
```

A row 2 hit is fixed in the tree. When the term is public after all, narrowing or disabling its
denylist entry is the maintainer's decision, written as a dated comment in the denylist.

## Maintainer rows

The scans match only what they are told to. These rows are read by a person.

| # | Read | Passes when |
|---|---|---|
| 11 | The repository's name and description, published the moment it is created | neither reveals anything private |
| 12 | README, docs, agent instructions, comments, test fixtures | they meet "Only public content" in the [org rules](README.md#what-belongs-here) |
| 13 | Every file from row 9 | no name, host or screen content inside |
| 14 | Vendored and copied code | each keeps its license and copyright notice |
| 15 | The org's repository list | the repository is in it |

## Create and push

The maintainer does these after `passed`, in this order.

| # | Step | Done when |
|---|---|---|
| 16 | In personal GitHub settings, turn on "Keep my email addresses private" | a web merge is attributed to a noreply address |
| 17 | Create the repository empty, then set the `PRIVATE_TERMS` secret from the denylist used for row 2 | the secret exists before the first push |
| 18 | Push the tree, then turn on private vulnerability reporting and require `ci-ok` on `main` | the `guards` and `ci-ok` checks are green on `main` |
