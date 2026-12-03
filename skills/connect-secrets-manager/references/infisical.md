# Connect Infisical

What the workflows read, and who does what. Steps marked OWNER are the person's; the rest an agent can do.

## What gets created

1. **OWNER: folders.** In the Infisical project and environment the workflows use, two folders (these
   are the defaults; the caller inputs `infisical-claude-path` and `infisical-github-path` change them):
   `/claude` for the model token, `/github` for the GitHub App credentials. Names are case-sensitive.
2. **OWNER: the secrets in them.** The exact names and which folder each belongs to are listed in
   [`docs/onboarding.md`](../../../docs/onboarding.md#secrets-in-infisical); do not copy them here, the
   workflow and that page are the source. [`set-up-ci-flows`](../../set-up-ci-flows/SKILL.md) says
   when to create them.
3. **OWNER: one machine identity with Universal Auth.** Organization, Access Control, Identities, create
   an identity, add Universal Auth (narrow the IP allowlist if it offers one). Add the identity to the
   project with a role that can **read** secrets in that environment, **limited to those two folders**
   and nothing else. Generate a client secret on its Universal Auth page and copy the Client ID and the
   Client Secret. Menu labels vary by Infisical version.
4. **OWNER: the two repository secrets**, from the identity. In the owner's own terminal, each prompts
   for the value with hidden entry:

   ```bash
   gh secret set INFISICAL_CLIENT_ID --repo OWNER/NAME
   gh secret set INFISICAL_CLIENT_SECRET --repo OWNER/NAME
   ```

   (The review-loop wizard, [`scripts/onboard-review-loop.sh`](../../../scripts/onboard-review-loop.sh),
   does the same over stdin.)
5. **The two repository variables** (not secret; an agent may set them):

   ```bash
   gh variable set INFISICAL_DOMAIN --body 'https://YOUR-INFISICAL-HOST' --repo OWNER/NAME
   gh variable set INFISICAL_PROJECT_SLUG --body 'YOUR-PROJECT-SLUG' --repo OWNER/NAME
   ```

   The callers read them as `${{ vars.INFISICAL_DOMAIN }}` and `${{ vars.INFISICAL_PROJECT_SLUG }}`, so a
   change of host is a variable change, not a pull request in every repository. Several repositories can
   share the same identity and the same two values; an organization-level secret and variable work too.

Done when `gh secret list` and `gh variable list` show the four names (see the parent skill).

## Traps

- **The identity reads only those folders.** A project-wide read role puts every secret within reach of
  a workflow. The review loop fetches one secret per step by name, but the identity is the real limit.
- **Overwriting `INFISICAL_CLIENT_ID` / `INFISICAL_CLIENT_SECRET`** repoints every workflow in the
  repository that uses them (the `@claude` mention caller reads the same two). Check before replacing.
- **Names and folders are exact.** A missing or misspelled name fails the run at the fetch step, not at
  setup.
- **A private key is stored whole**: the contents of the `.pem`, BEGIN and END lines included. Delete the
  downloaded file afterwards.
- **An unset variable expands to an empty string.** A caller with no `INFISICAL_DOMAIN` variable passes an
  empty `infisical-domain`; set both variables before the caller merges.
- **The host must be reachable from the runner.** A self-hosted Infisical behind a VPN or an IP allowlist
  fails from GitHub-hosted runners.
- **Client secrets expire** if the identity was given a TTL. A fetch that worked and then fails with an
  authentication error usually means that.
- **A 403 means "cannot see", not "absent".** Do not conclude a secret is missing from a failed list.
