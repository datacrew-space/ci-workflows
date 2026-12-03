---
name: connect-secrets-manager
description: Connect a GitHub repository to the secrets manager that holds its CI credentials, so the reusable workflows in this repository can fetch them. Use when the owner says "connect my secrets manager", "set up Infisical for CI", "where do the CI tokens live", "create the machine identity", or when set-up-ci-flows reaches its first step, or when a workflow run fails to fetch a secret.
---

# Connect a secrets manager

The reusable workflows here never hold a credential in the repository. They authenticate to a secrets
manager with one machine identity and fetch each secret by name at run time. This skill connects a
repository to that manager. [`set-up-ci-flows`](../set-up-ci-flows/SKILL.md) then tells the owner which
tokens to store in it.

## Steps

1. **Find out which provider.** Ask the owner, or detect it: a repository variable `INFISICAL_DOMAIN`,
   a caller passing `infisical-domain`, or a mention of Infisical means Infisical. Today only Infisical
   is supported (see "Adding a provider" below). If the owner uses another one, say so plainly and stop.
2. **Follow that provider's reference file.** Infisical: [references/infisical.md](references/infisical.md).
   It says what the owner creates, which secrets and variables the repository gets, and the traps.
3. **Check by name.** Done when the repository has both secrets and both coordinates variables, which you
   can prove without reading a value:

   ```bash
   gh secret list --repo OWNER/NAME     # INFISICAL_CLIENT_ID and INFISICAL_CLIENT_SECRET
   gh variable list --repo OWNER/NAME   # INFISICAL_DOMAIN and INFISICAL_PROJECT_SLUG
   ```

   `scripts/check-ci-setup.sh OWNER/NAME` prints the same four lines as PASS, MISSING or UNKNOWN.

## Rules

- **Never ask for, accept, print or log a secret value in chat**, and never put one on a command line.
  The owner pastes values into the secrets manager's own page, or into the hidden prompt of
  `gh secret set NAME --repo OWNER/NAME` in their own terminal. You work from names.
- The coordinates (host, project slug) are not secrets: set them with `gh variable set`.
- Creating the machine identity and pasting its Client Secret is the owner's. Do not try to automate it.

## Adding a provider

The reusable workflows currently fetch secrets only from Infisical, through a pinned
`Infisical/secrets-action` step per secret. Another provider (Keeper, AWS Secrets Manager, and so on)
therefore needs two things: a change to the workflows so they can fetch from it, and a reference file
here, `references/<provider>.md`, that covers the same ground as the Infisical one (what to create, the
credentials the repository holds, the variables, the traps). Until the workflow change exists, a
reference file would describe a setup that does not work, so there are none. Plain GitHub secrets
(`secret-source: github`) are an option for some of the other workflows, not for the review loop.
