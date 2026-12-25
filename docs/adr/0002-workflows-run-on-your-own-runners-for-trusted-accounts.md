---
status: accepted
---

# Workflows run on your own runners, and only for trusted accounts

An adopting organisation may run its CI on its own machines because GitHub-hosted minutes are
unavailable, capped or unwanted. Agents that meet a job routed to a GitHub-hosted runner, which then
never starts, read it as a fault and try to fix it: they move it onto a self-hosted label or widen
the trusted list. Usually that job was hosted on purpose. We decide that **every job a trusted account
causes in a private repository runs on the organisation's own runners**, CD and release included,
and that **everything else is hosted by design**. If hosted minutes are unavailable, such a run does
not start, and that is the intended result.

## Decision

1. **Trusted work runs on your own runners.** A job runs self-hosted when the rule in
   [`docs/select-runner.md`](../select-runner.md) holds:
   - the repository is private;
   - the event is `push`, `pull_request` or `workflow_dispatch`;
   - the actor and the triggering actor are both trusted accounts;
   - for a pull request, its author is trusted and its head branch is in the same repository.

   The runner comes from a repository variable (`CI_RUNS_ON`, or a pool-specific one such as a
   Docker-capable pool), never from a label written into a workflow. A workflow that hard-codes a
   GitHub-hosted label for such a job is a bug.
2. **Trust is by account, not by token.** A workflow sees which account acted, not which credential
   it used. "Recognised" means the account is on the trusted list, which is read from the base commit
   so that a pull request cannot add its own author.
3. **Everything else is hosted, by design.** This covers:
   - public repositories;
   - untrusted actors and forks;
   - re-runs by someone untrusted;
   - other events.

   If hosted minutes are unavailable, these runs do not start. Do not "fix" that by adding a
   self-hosted label, widening `trusted-actors`, or registering a self-hosted runner for a public
   repository. Each of these runs code you did not review on your own machine. A change to who may
   use the runners is a decision for the owner, recorded as an addendum here.
4. **CD and release run on your own runners too.** They are trusted work by construction:
   - [`release.yml`](../../.github/workflows/release.yml) refuses any event but `push`,
     `workflow_dispatch` and `schedule`, and has no hosted fallback;
   - the publish and deploy-record jobs that follow it run in the same run, gated on
     `release-created` (issues 125 and 136);
   - [`continuous-deployment.yml`](../../.github/workflows/continuous-deployment.yml) runs as a job of
     the caller's CI on `main`.

   Callers pass their own pool. Jobs that build images use a pool with a Docker daemon. Deploying is
   pull-based: a deployer on the host follows the deploy branch or the release record, so no runner
   needs a route into production. See [`docs/infra-deploy.md`](../infra-deploy.md) and
   [`docs/release.md`](../release.md).
5. **The runner choice also runs on your own runners.** Selecting the runner must not itself need a
   hosted machine. Otherwise every run of a repository without hosted minutes stops before it starts.
6. **Agent dispatch is trusted work only when a trusted account caused it.**
   [`ready-when-green.yml`](../../.github/workflows/ready-when-green.yml) and
   [`dispatch-ready-issues.yml`](../../.github/workflows/dispatch-ready-issues.yml) start agents that
   write code, so an untrusted account must never be able to set them off. They start from
   `workflow_run`, `pull_request_target`, `schedule` or `issues` events, which rule 1 does not list,
   and they count as trusted work under these conditions:
   - for an `issues` event, the account that applied the ready label is trusted;
   - for a pull request event or a `workflow_run` it causes, the pull request's author and the
     triggering actor are trusted, and its head branch is in the same repository;
   - for a `schedule`, the run acts only on issues whose ready label a trusted account applied, and on
     pull requests a trusted account opened.

   The trusted list is the one rule 2 describes, read from the default branch. When these conditions
   hold, the jobs run on your own runners. When they do not, the workflow dispatches nothing. It does
   not fall back to a hosted runner, because the risk is the agent run, not the machine.

## Consequences

- An agent that finds a hosted job not starting first checks it against rule 3. If the job is
  hosted by design, it reports that and stops; it does not move the job.
- Follow-ups:
  - `select-runner.yml` runs its own `select` job on `ubuntu-latest`, so its callers need a hosted
    machine before anything else starts. It should run where rule 5 says.
  - `continuous-deployment.yml` defaults `runs-on` to `"ubuntu-latest"`. It should require the input,
    with no hosted default, as `release.yml` does.
  - Callers that pass a hosted label literally (for example a `review-off-notice` job, or a hosted
    `runs-on` given to `ready-when-green.yml` or `dispatch-ready-issues.yml`) should pass the
    repository variable instead, where the job is trusted work.
  - `ready-when-green.yml` and `dispatch-ready-issues.yml` do not yet check who applied the label or
    opened the pull request. They need the rule 6 check before they dispatch, and a test showing that
    a label applied by an untrusted account starts nothing.

## Addendum (2026-12-23, Renovate is a trusted account)

The owner decided that Renovate is an approved account in every repository, because Renovate is how a
repository receives new versions of these workflows. Without this, its pull requests in a private
repository go to a hosted machine (rule 3). Where hosted minutes are unavailable they are never checked
or reviewed, so the repository stays on its old pin.

- `scripts/select_runner.py` adds `renovate[bot]` to every non-empty trusted list. A caller does not name it.
- Every other condition of rule 1 still holds: a private repository, an allowed event, a trusted account
  for a re-run, and a head branch in the same repository. Public repositories stay hosted.
- The `local-runners:` form is unchanged. It gives each account its own label, and Renovate has none.
- A caller with its own hand-written trust check must add `renovate[bot]` itself, or use the selector.

The accepted risk: the code of a new dependency version runs on the organisation's runners before
anyone has reviewed the pull request.

## Addendum (2026-12-16)

The owner changed rules 1 and 3: the rule is by account, in public repositories as well as private ones.
Trusted accounts use the self-hosted runners and everyone else GitHub-hosted, whatever the visibility.

- In a public or internal repository, `select-runner.yml` answers self-hosted only when the variable
  `CI_RUNNER_GATE` is `enforced`, as well as the other conditions of rule 1. Unknown visibility is hosted.
- A pull request can edit its own workflow, so no check in a workflow protects the runner. The runner's
  job-started hook must refuse untrusted accounts itself. `scripts/check_runner_gate.py` tests a hook against
  synthetic events; a hook that only logs fails. The owner sets the variable only after every self-hosted
  runner the repository can reach passes.
- Rule 5 is unchanged: the selector job runs on the caller's pool only for a private repository and is hosted
  otherwise.
- Do not register a self-hosted runner for a public repository whose hook does not enforce.
- Renovate (addendum above) stays hosted in a public repository: the runner's hook refuses it unless the owner names it.

## Addendum (2026-12-25, a published release is an allowed event)

Rule 1 lists `push`, `pull_request` and `workflow_dispatch`, and rule 4 says releases run on your own
runners. A workflow that starts from `release: published` met rule 4 but was sent to a hosted machine by
rule 1. `scripts/select_runner.py` now also accepts the event `release`.

Who may use the runners does not change. The actor of a `release` event is the account that published the
release, it must be on the trusted list, and in a public repository `CI_RUNNER_GATE` must be `enforced`.
A release runs the workflow file and the code of its tag, and only an account with write access can
publish one.
