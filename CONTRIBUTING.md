# Contributing to PyMedPhys

Use a branch based on `main`, or on the branch of an open pull request that your
change depends on, and open a pull request for your changes.
The older `master` and release-maintenance branches are retained as read-only
history.

## Keep patient data out of public posts

Issues, pull requests, discussions, and their comments are public, and anyone can download the files attached to them. Never post anything that identifies a patient: clinical DICOM files, treatment or delivery records, logs, screenshots, or file names that show a patient's name, ID, or date of birth. Use anonymised or synthetic data instead.

If identifying information is posted, tell the maintainers privately, by the email address in the [security policy](https://github.com/pymedphys/pymedphys/blob/main/SECURITY.md), rather than in a comment.

Maintainers then remove it:

1. Edit the post to replace the information with `[REDACTED]`, or delete the comment. Hiding a comment is not enough, because anyone can expand it again.
2. Open the post's edit history (**edited**), and delete each revision that contains the information (**Options**, then **Delete revision from history**).
3. If the information is in a title, or cannot be removed by editing, an admin deletes the issue or archives the pull request, because GitHub keeps every earlier title. An organisation owner must first allow admins to delete issues. Archiving hides a pull request from everyone except admins; to remove it permanently, ask GitHub Support.
4. If the information was committed to a branch or pull request, follow GitHub's guide to [removing sensitive data from a repository](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).
5. Ask GitHub Support to remove any files that were attached to the post.
6. Tell the person who posted it, so that they can follow their organisation's privacy procedures.

Then check while signed out of GitHub: the information must no longer appear in the post, its edit history, its earlier titles, its attachments, or the repository's history. Copies in forks and clones, and emails that GitHub has already sent to people watching the repository, cannot be recalled.

## Set up a development environment

Start with the [workstation setup guides](https://docs.pymedphys.com/en/latest/contrib/setups/index.html)
for Windows, Linux, or macOS. With Git and
[uv](https://docs.astral.sh/uv/getting-started/installation/) installed, run:

```bash
git clone https://github.com/pymedphys/pymedphys.git
cd pymedphys
uv python install 3.14
uv sync --python 3.14 --locked
uv run pre-commit install
```

If you do not have permission to push to this repository, fork it first and
clone your fork instead. Create a working branch before committing.

The development environment uses the dependencies recorded in `uv.lock`.
The current source supports Python 3.12–3.14; Python 3.14 matches the quick CI
run. See the [repository guide](https://docs.pymedphys.com/en/latest/contrib/info/file-structure.html)
for the source layout.

## Check your changes

From the repository root:

```bash
uv run pre-commit run --all-files
uv run pymedphys dev tests -m "not slow"
uv run pymedphys dev docs
```

The [documentation guide](https://docs.pymedphys.com/en/latest/contrib/info/docs-guide.html)
explains where to edit pages and how to inspect the built site.
The [workflow guide](https://docs.pymedphys.com/en/latest/contrib/info/workflows.html)
describes additional checks, conditional coverage, and troubleshooting.

## Open and review a pull request

These rules apply to every pull request, including those from the
[maintainers](https://github.com/pymedphys/pymedphys/blob/main/AGENTS.md#project-maintainers),
except where a rule says otherwise.

We welcome AI assistance with finding defects, writing patches and tests, and
reviewing code. If you submit a change or ask an agent to submit it for you,
you are responsible for understanding it, checking the evidence, and seeing it
through review.

- **Scope.** Keep each pull request small, digestible, and focused on one
  concern. As a sizing guide, aim for no more than about 400 lines of
  hand-written change, excluding tests and documentation; all files still need
  to be reviewable. Split larger work before requesting review. Keep generated
  data (lock files, generated tables, propagated requirements) separate from
  hand-written logic where possible, so reviewers check the generator and its
  tests rather than the generated lines.
- **Related work.** When planning a change, search open issues and pull
  requests by the affected function, device, or workflow. Before requesting
  review, link related work and explain how the changes fit together. If two
  changes duplicate each other or assume different behaviour, agree with the
  other author which change to pursue or which should go first.
- **Pace.** Have no more than five of your pull requests ready for review at
  once, across all of your work; check your count before marking one ready.
  Keep the rest in draft or on a branch, and record the order you propose in
  the related issue or tracking issue. If you
  already have more than five ready, move the rest to draft; maintainers may
  also move them for you. Flag urgent findings promptly in the issue, so
  maintainers can reprioritise; report a suspected security vulnerability
  privately instead, as the
  [security policy](https://github.com/pymedphys/pymedphys/blob/main/SECURITY.md#reporting-a-vulnerability)
  describes. The CI and Security Scan workflows skip their jobs on draft pull
  requests, and marking one ready for review starts both. This limit, and
  keeping stacked pull requests in draft, protect the maintainers' review
  time, so the maintainers may set a different pace for their own work in its
  tracking issue. Write access to the repository alone does not make someone
  a maintainer.
- **Documentation and evidence.** Ship relevant tests and evidence with the
  change: NumPy-style docstrings for new or changed public functions, classes,
  and CLI options (behaviour, failure modes, and any standard clause they
  implement), user documentation for user-visible changes, and a
  `CHANGELOG.md` entry. Documentation-only changes need documentation checks,
  such as a documentation build with warnings as errors, not invented runtime
  tests or docstrings.
- **Scientific review.** For a change that can alter a calculated result, the
  interpretation of device data, or the meaning of an exported treatment plan,
  give a concrete input and expected result. Explain how you established that
  expectation independently of the proposed code. For example, check a dose
  voxel's physical position against a calculation from the DICOM definition.
  Before merge, a second person familiar with the workflow checks the
  evidence and confirms the expected result in the pull request. Their review
  should say what they checked and which inputs or devices their conclusion
  covers. AI reviews are welcome on all pull requests, but on a
  contributor's pull request they do not replace this check. On a
  maintainer's own pull request, an AI review can perform the same evidence
  check. To count, it must confirm the independently established expected
  result in the pull request, describe what it checked and which inputs or
  devices its conclusion covers, and state its model and reasoning level. As
  of December 2026, use high reasoning on Claude's Opus or Codex's Sol model,
  or a newer model of at least that tier, with Fable or Astra preferred. The
  maintainers update this floor as models change. If you cannot find a
  suitable person, say so in the pull request, and a maintainer will arrange
  the check or keep the question open in the issue or draft pull request
  until someone with that experience can answer it.
- **Changelog.** Consolidate related entries made on the same branch: update
  the existing entry to describe the final effect rather than the sequence of
  edits. File each entry under the section for its main effect; a change that
  can break existing code or installations belongs under breaking changes. Describe changes relative to the last stable release, since development releases are not recorded: fold a change to something added since that release into that thing's entry, remove the entry when the thing itself is removed, and compare with the stable release, never a development one. End each entry with links to the pull requests that make the change.
- **Description.** State the scope, what is deferred, how the change was
  verified, and what reviewers should check first. Describe the state being
  merged, not the revisions made during review.
- **During review.** Respond to feedback, resolve merge conflicts, and keep
  the description current. After resolving a conflict, check the resulting
  diff and rerun the affected checks. If you need to set the work aside, move
  the pull request to draft and say what it needs before review can resume.
- **Readers.** Many PyMedPhys users, contributors, and reviewers are
  physicists and other scientists rather than full-time software developers.
  Write pull request descriptions, issues, and reviews so that they can follow
  them:
  - start with a plain summary of what changes for users and why;
  - explain the problem with a concrete example of what went wrong, and each
    change by its effect, not only by the code it touches;
  - explain or avoid jargon, and show before-and-after examples, such as an
    error message, where they help;
  - keep the detail a reviewer needs to check the implementation, in a
    clearly labelled later section such as "Reviewer focus".
- **Reviews.** Explain each finding by what would go wrong and for whom, then
  give the evidence and a suggested fix, and say plainly which findings must be
  fixed before approval. Rely on CI's results for the commit under review
  instead of re-running the tests, linters, and builds that CI runs. Spend
  review effort on what CI does not check, such as independent reference
  values, counterexamples, and configurations that CI does not exercise.
- **Stacked pull requests.** When a change depends on another open pull
  request, open it against that pull request's branch and name the parent in
  the description. Keep the child in draft while the parent is open, unless
  the maintainer exception under **Pace** applies. Merge (do not rebase) the
  parent's changes into it before review and before merge, and retarget it to
  `main` once the parent merges. If the parent's branch is in a fork and
  cannot be targeted here, keep the child on a branch in your fork until the
  parent merges.
- **Deprecation.** Do not deprecate an interface until its replacement and
  migration guidance are released. Until then, disclose known limitations or
  risks in the documentation, and with runtime warnings that are not
  deprecations where the risk warrants them, so that a stalled replacement
  never leaves users on a deprecated interface with nowhere to go.
- **Dependencies.** Add a new third-party dependency with, or immediately
  before, its first verified consumer. Correcting a declared constraint to
  match what CI tests is not a new dependency.
- **Programmes of work.** Record the scope, decisions, and roadmap of work
  that spans many pull requests in a design document, and list its pull
  requests in a tracking issue, where each pull request maintains its own
  entry, and record the proposed order of the remaining work there (see
  **Pace**). A pull request that changes a decision updates the design document,
  the user documentation, and affected code together. Plan milestones by
  outcome rather than by a fixed number of pull requests, and distinguish
  planned, merged, and released behaviour. Tests, traceability, and evidence
  ship with each implementation, even when a later milestone consolidates
  them.

Explain the problem, the change, and how you checked it. Ask a maintainer to add
the `full-test` label when broader OS/Python coverage and integration tests are
needed; the `database` label requests the database tests.

`CI Summary` and `Security Summary` are the required checks. The individual
jobs remain visible in the PR's checks list and **Checks** tab. A green summary
means the checks selected for that run passed, not that every possible test ran.

Contributors with Write access can add a PR to the merge queue once its required
checks pass, review conversations are resolved, and an eligible reviewer has
approved. The branch need not include the latest `main`: the queue tests the
prospective merged state with the quick Ubuntu/Python 3.14 unit matrix and
every integration, database and security check. A nightly run on main and
releases run the full OS/Python matrix; platform failures first discovered on
main are corrected or reverted there. Admins may explicitly bypass GitHub's
`main-reviews` ruleset when merging a pull request, whoever wrote it.
Every pull request to `main` still needs approval from a member of the
PyMedPhys Maintainers team and must pass required CI. Changes covered by
**Scientific review** also require the evidence check described above.
Approvals are not automatically dismissed by later commits, so request another
review when making substantive changes after approval.

For help with Git and GitHub, see
[GitHub's pull request documentation](https://docs.github.com/en/pull-requests).
Use [Discussions](https://github.com/pymedphys/pymedphys/discussions) for questions
and [Issues](https://github.com/pymedphys/pymedphys/issues) for reproducible bugs.
Follow the [security policy](https://github.com/pymedphys/pymedphys/blob/main/SECURITY.md)
when reporting a suspected vulnerability.

## Coordinates, dimensions, and grids

Code, tests, and documentation that handle coordinates, array dimensions, or grids follow one convention for their order and one meaning for each word that names them. Read [Coordinates, dimensions, and grids](https://docs.pymedphys.com/en/latest/contrib/info/grid-convention-design.html) before you write or change such code: it gives the three rules and the vocabulary, with the examples that show why they matter. [`AGENTS.md`](https://github.com/pymedphys/pymedphys/blob/main/AGENTS.md#coordinates-dimensions-and-grids) repeats the rules and the vocabulary for coding agents.

## Language

Use Australian/British English in prose, documentation, comments, and user-facing
text. Preserve code identifiers, command/API names, official product names, and
exact quotations where their spelling must remain unchanged.
