# One licence for every repository

Repositories in this organization use the MIT licence with the copyright holder `DataCrew LLC`. The
[LICENSE](../LICENSE) of this repository is the standard text. [`scripts/check_license.py`](../scripts/check_license.py)
compares the root licence with it; only the year may differ. If the root `pyproject.toml` or `package.json`
names a licence, it must be the same one.

| Repository | Result |
|---|---|
| Public, no licence file | fails |
| Private, no licence file | passes; `go-public` asks for a licence before the repository is published |
| Any, with a licence file | the file and the manifests must match |

Licences in subdirectories are not checked, because vendored code keeps its own.

## How it reaches a repository

The `lint` job of [`python-ci.yml`](python-ci.md) runs the check from the caller's pinned `tooling-ref`.
Renovate moves that pin ([renovate.md](renovate.md)), so a change to the check arrives in the pull
request that moves it. Renovate itself cannot add or compare a licence file. The step runs only for
repositories owned by `datacrew-space`; other owners who call the workflow keep their own licence. A
repository that does not call `python-ci.yml` can run the script from its own CI.

## Adopt it

Copy `LICENSE` from this repository, then set `license = "MIT"` in `pyproject.toml` or
`"license": "MIT"` in `package.json`. Merge that before the pin bump that brings the check. If the
repository holds code from another project, keep that project's notice in a `THIRD_PARTY_NOTICES` file.

## Exceptions

A repository that keeps another licence has an entry in
[`configs/license-exceptions.json`](../configs/license-exceptions.json) with its SPDX id and a reason. The
owner approves an exception in the pull request that adds it. A repository cannot exempt itself.
