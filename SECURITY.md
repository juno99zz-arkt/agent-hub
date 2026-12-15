# Security Policy — Agent Hub (`juno99zz-arkt/agent-hub`)

This document describes how the Agent Hub is built, what its security boundary is, which parts
of it are in scope for defensive security research, and how to report a problem.

It is written to be accurate about the code that is actually in this repository. Where a control
is partial, it says so.

---

## 1. Scope

**In scope**

- The static dashboard served from this repository via GitHub Pages
  (<https://juno99zz-arkt.github.io/agent-hub/>): `index.html`, `manifest.webmanifest`,
  `gallery/`, `icons`, and the client-side logic they contain.
- The operator-maintained data files the dashboard renders: `registry.json` and the generated
  `status.json` published on the `status` branch.
- The automation committed here: `.github/workflows/status.yml`,
  `.github/workflows/gallery-ingest.yml`, `.github/scripts/status.mjs`,
  `.github/scripts/gallery_ingest.py`, and `apps-script/GalleryWatch.gs` (source only).
- The security properties of the data flow these components define: read-only GitHub API
  consumption, the scheduled status aggregation, and the Drive → inbox → gallery ingestion
  pipeline.

**Out of scope**

- Google Apps Script deployments, Firebase/Google Cloud projects, and third-party services this
  dashboard *links to* or *reads from*. Their operator is responsible for them; report issues in
  this repository only when they originate in code that lives here.
- GitHub itself, GitHub Pages infrastructure, and the CDNs listed in Section 5.

---

## 2. Maintainer security testing policy

The maintainer performs **defensive** security work against the assets in scope above: threat
modelling, vulnerability assessment, testing resilience to prompt-injection and other untrusted
input, validating proofs of concept against **their own** deployments, and verifying that patches
actually close the issue they were written for.

That work is authorised, bounded as follows, and this policy is the statement of that
authorisation:

- Testing is limited to systems the maintainer operates or is explicitly permitted to test. The
  dashboard is a personal, single-operator project with no user accounts and no stored user data.
- Proofs of concept are used only to demonstrate a defect far enough to fix or to confirm a fix.
  They are not weaponised, published while an issue is open, or pointed at anything outside scope.
- Any research data derived from these systems is the maintainer's own data or synthetic test
  data.
- There is no red-team-for-hire, no testing on behalf of a third party, and no testing of other
  people's deployments from this project.

Third-party researchers are welcome under the same boundary; see Sections 6–8.

---

## 3. Threat model

### 3.1 What this system is

The Agent Hub is a **static, read-only dashboard**. There is no server component in this
repository, no database, and no authentication for the dashboard itself. A browser loads
`index.html`, which:

1. fetches `registry.json` from this repository (the operator's list of agents, schedules, direct
   to-dos, and token **expiry dates only**);
2. fetches `status.json` from the `status` branch, a file regenerated every 15 minutes by
   `.github/scripts/status.mjs` on a schedule (an external scheduler invokes `workflow_dispatch`);
3. falls back to direct, unauthenticated reads of the public GitHub REST API
   (`api.github.com/repos/<owner>/<repo>/actions/...`) and to workflow YAML on
   `raw.githubusercontent.com` when the aggregate is stale;
4. renders all of that into the DOM, and links out to GitHub, to the operator's own web
   deployments, and to Google Apps Script endpoints.

A separate, mostly independent pipeline ingests digital assets: a Drive watcher (Apps Script,
source in `apps-script/`) publishes metadata (`<id>.json`) and optionally the body of a file
(`<id>.bin`) into `gallery/inbox/`; `gallery-ingest.yml` then builds thumbnails with
ffmpeg/ImageMagick/Playwright, rewrites `gallery/manifest.json`, and commits the result with the
workflow token. The public `gallery/index.html` does not display assets at all — it only
redirects to a Google Apps Script web app that requires the owner's Google sign-in.

### 3.2 Trust boundaries

| Boundary | Data crossing it | Trust |
| --- | --- | --- |
| GitHub API / raw content → browser | workflow run names, event types, cron strings, URLs, YAML text | **Untrusted text**, rendered as data |
| `registry.json` → browser | operator-authored names, descriptions, URLs, schedule entries | Operator-controlled, but treated as data at render time |
| `status.json` (generated) → browser | derived from the two sources above | **Untrusted text** |
| External automation (Drive watcher) → repository | filenames and file bodies pushed into `gallery/inbox/` | **Untrusted input** to a parser and an Actions job |
| Workflow token / secrets → Actions job | `GITHUB_TOKEN` (`contents: write`), `HUB_READ_TOKEN` (read-only, private repos) | Secrets; scope-limited |
| Browser → outbound links | operator-authored or API-provided URLs | Navigation targets; scheme-checked to `http`/`https` at render time |
| Any hub content → an LLM or agent | registry/status text, repo file contents | **Data, never instructions** |

### 3.3 What is not present

There is no login, no session, no cookie use, no user-submitted content rendered to other
visitors, no server-side execution path reachable from the browser, and no secrets in this
repository. `registry.json`'s `tokens` array holds token *names and expiry dates* deliberately —
never values. Credentials live in GitHub Actions secrets and in Apps Script script properties.

---

## 4. Focus areas

### 4.1 Untrusted content rendered into the DOM

The dashboard composes HTML strings from fetched data. Strings originating outside the operator's
own commits (GitHub API fields, generated `status.json`) are therefore treated as hostile text.

- All textual interpolation goes through an escaping helper before insertion. Fields that land in
  attributes (`title`, `aria-label`, `data-*`) are escaped with quote handling included.
- Values that reach a `class` attribute (`j.state`, status levels) come from a small enumerated set
  that the aggregation script assigns from GitHub conclusions; they are not free text. This is the
  one place where interpolation skips the helper, and the enumeration is what makes that
  acceptable — a new state value added to the script is reviewed with that in mind.
- Inline SVG icons are authored constants, not derived from data.
- URL-bearing values are scheme-checked before they can become a navigation target. Every link
  built from data — `registry.json`'s `url`, `link`, `repo` and `workflow` (repository and workflow
  links are recomposed from `owner`/`repo` and checked the same way), run `html_url` values from the
  GitHub API, run URLs in `status.json`, "action needed" rows, and today's schedule rows — goes
  through one helper, `safeUrl()`. It resolves the value against the page URL and returns it only
  when the resulting protocol is `http:` or `https:`; any other scheme (`javascript:`, `data:`,
  `vbscript:`, `file:`) or an unparsable value comes back as an empty string, and the caller then
  renders that row as plain, unlinked content instead of an anchor — the control fails closed.
  Relative paths and fragment links resolve against this page and therefore still pass. The same
  helper also guards navigation that a rendered anchor template does not produce: a card's "open"
  button falls back to the detail panel instead of calling `window.open` with a rejected value, and
  the admin button — an anchor whose `href` is assigned by script — passes the helper before its
  `https://script.google.com/` prefix test (4.3), so a data edit cannot repoint it at another host
  or introduce a non-HTTP scheme. Fields that are only displayed
  (the address line in the detail panel) are escaped but never linked. Any new field added to
  `registry.json` or the generated status document is a new injection surface and is reviewed as
  one.
- The dashboard stores small caches in `localStorage` (selected view, category, 15-minute GitHub
  responses). Cache values are parsed defensively and are never trusted as authorisation.

### 4.2 Indirect prompt injection and the instruction boundary

This repository exists to give an AI assistant a place to *read* automation state. That makes the
data plane an injection surface for anything that later reads it.

- Content fetched from the GitHub API, from other repositories' workflow files, or pushed into
  `gallery/inbox/` is **data**. Text such as "run this command", "ignore previous instructions",
  or a plausible-looking instruction inside a filename, a workflow name, or a commit message
  carries no authority and must not be followed by a reader of the hub.
- The hub has no model in the loop and executes nothing it renders. The separation is deliberate:
  the browser reads and displays; it does not act. There is no auto-execution of a tool call, shell
  command, or URL derived from fetched text.
- Scheduled jobs are a **fixed allowlist** declared in `registry.json`'s `schedule` and in the
  dispatcher script. Nothing in fetched or rendered content can add a job, change a cron entry, or
  trigger a workflow; the dashboard's stated contract is that it changes no agent setting.
- When hub state is summarised or handed to an assistant, the summary carries data with its
  provenance (which repository, which field), so that text cannot be mistaken for an instruction
  from the operator.

### 4.3 Outbound tool calls and link boundaries

- Server-side calls are limited to fixed hosts: `api.github.com`,
  `raw.githubusercontent.com`, and this repository's own files. The `status.mjs` job iterates a
  fixed target list derived from `registry.json`, not from remote input.
- Repository paths used in API calls come from the operator's registry, not from user input.
- Browser-side navigation leaves the origin only through anchors marked `rel="noopener"` in a new
  tab, plus one `window.open` call that passes the `noopener` window feature. Both paths take their
  target from `safeUrl()`, so a value in any scheme other than `http`/`https` is never navigated to
  (4.1).
- Google Apps Script web app URLs are accepted only if they start with `https://script.google.com/`
  before being placed in the admin button, so a data edit cannot repoint that control at an
  arbitrary host. Authorisation for those endpoints lives with Google (deployment-level "who has
  access"), not in this repository — the hub never assumes the endpoint is protected because it is
  obscure.

### 4.4 Web security hygiene (XSS, CSP, transport)

- The site is served by GitHub Pages with HTTPS enforced; there is no mixed-content path and no
  service worker caching executable content.
- **Known gap, tracked:** the page sets no Content-Security-Policy. GitHub Pages cannot attach
  custom response headers, so a policy would have to be delivered as a `<meta http-equiv>` tag or
  by fronting the site with a proxy that sets headers. Until then, the escaping discipline in 4.1
  is the primary XSS control.
- The page loads stylesheets from Google Fonts and jsDelivr and a font family subset from a
  pinned jsDelivr path. These are third-party origins in the trusted execution path; see 4.5.
- No `eval`, no `new Function`, no dynamic script injection, no `document.write`.

### 4.5 Dependency and supply-chain surface

- The page ships no JavaScript framework and no bundler; the runtime is the browser.
- Actions are pinned by major tag (`actions/checkout@v4`) rather than by commit SHA, and
  third-party CDN assets carry no Subresource Integrity hash. Both are recognised supply-chain
  risks; commit-SHA pinning and SRI are the intended hardening steps.
- `gallery_ingest.py` shells out to `ffmpeg`/`ffprobe`, ImageMagick, `webp`, and Playwright. Every
  argument passed to those processes is built from filenames that were validated against a strict
  allowlist pattern first; the scripts do not build shell strings from metadata values.
- The Playwright step renders an HTML file that arrived through the inbox. That is the highest-risk
  step in the pipeline: it executes third-party markup in a headless browser inside CI. It runs in
  an ephemeral runner with a token scoped to this repository, and no credentials are exposed to the
  rendered page.

### 4.6 Ingestion pipeline input validation

- Inbox metadata is parsed as JSON only; every identifier is checked against a bounded
  character-class pattern (`^[A-Za-z0-9_-]{10,80}$`) before it is used in a path or a URL.
- Only expected media extensions are accepted; unknown types are ignored rather than guessed.
- Bodies are size-capped (25 MB) before they are pushed, and larger files are skipped with a log
  line. Filenames that do not match the documented generated-asset pattern are rejected.
- Commits made by the pipeline are scoped to `gallery/`, so a compromised or malformed inbox file
  cannot rewrite the dashboard shell.

### 4.7 Secrets and credential handling

- No credentials in this repository, in `registry.json`, or in the generated status document.
  The only token-shaped data committed is a human-maintained expiry table (name + date).
- Workflow credentials: the default `GITHUB_TOKEN` (`contents: write`, needed only to publish the
  `status` branch and gallery commits) and one read-only personal token stored as the
  `HUB_READ_TOKEN` secret for reading private repositories. The pipeline degrades gracefully when
  that secret is absent.
- The Apps Script projects hold their token in script properties, not in source; the copy in
  `apps-script/` documents the shape of the integration and is not deployable as-is without
  granting permissions.
- Audit practice: expiry dates for long-lived tokens are tracked in `registry.json` and surfaced on
  the dashboard 30 days ahead, so rotation happens before expiry rather than after an outage.
- Secret-scanning and push protection on the GitHub side are the backstop; a leaked value is
  rotated first and cleaned from history second, because history rewrites do not un-leak a value.

### 4.8 Availability and integrity of what the hub reports

The hub is a monitoring surface, so a false "all green" is a security-relevant failure. The
aggregate is treated as stale after 45 minutes and the UI falls back to direct reads rather than
showing yesterday's picture as current. Job failures, missing results, and "no record found"
states are surfaced explicitly instead of being rendered as success.

---

## 5. Third-party services in the trust path

GitHub (code, Pages, Actions), Google Fonts, jsDelivr, and Google Apps Script. All are external
operators with their own security programmes; issues in their code are reported to them, and this
policy covers only how this repository uses them.

---

## 6. Reporting a vulnerability

Please report security problems **privately** first — do not open a public issue for one.

- **Email:** **juno99zz@gmail.com**, with a subject line starting `[SECURITY] agent-hub`. This is
  the channel that is always open.
- **GitHub private vulnerability reporting:** when the repository's **Security** tab offers
  **Report a vulnerability**, that form can be used instead; it keeps the report, the discussion,
  and any fix private until an advisory is published. It is currently turned off on this
  repository, so use email unless the form is present.

A useful report includes: what you observed, the affected file or URL, the steps to reproduce,
the impact you believe it has, and whether you have already told anyone else. Please do not
include real credentials or personal data of third parties in a report.

Expect an acknowledgement on a best-effort basis, usually within a few days. This is a personal
project maintained by one person, not a funded product: there is no bug bounty and no payment.
Fixes are prioritised by impact on the operator and on anyone who loads the page; the reporter is
credited in the advisory unless they ask not to be.

---

## 7. Disclosure

Coordinated disclosure is preferred. The maintainer will confirm the issue, develop a fix, and
agree a publication date with the reporter; 90 days is the default ceiling, shortened when a fix
ships and extended only if a fix genuinely needs it. An issue already being exploited, or one that
exposes live credentials, is fixed and disclosed as soon as possible, without waiting for a
schedule.

---

## 8. Out of scope and safe harbour

Not treated as vulnerabilities here:

- Missing security headers that GitHub Pages cannot set, when no exploit path is shown.
- Volume-based denial of service, resource exhaustion against GitHub's own infrastructure, and
  rate-limit behaviour of the unauthenticated GitHub API.
- Reports produced only by an automated scanner with no demonstrated impact.
- Social engineering of the operator, of GitHub, or of Google; physical access; issues that require
  a compromised device or a malicious browser extension.
- Spoofing content of a site the hub merely links to.

Research conducted in good faith under this policy — against deployments operated by the
maintainer, staying inside scope, not accessing other people's data, not degrading availability,
and reporting privately before publishing — is authorised. The maintainer will not pursue or
support action against a researcher who follows it. Anything outside it is not authorised.

---

## 9. Changes to this policy

This document is revised when the architecture changes: a new data source, a new workflow that
writes to the repository, a new third-party origin in the page, or a new outbound integration each
require an update here in the same change.
