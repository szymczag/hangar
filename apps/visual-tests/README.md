# Visual regression

Screenshots of the real application, compared pixel for pixel against baselines
committed to this repository.

## Why this exists

Four releases shipped with the same line in their notes: _the interface has not
been looked at in a browser._ Three defects reached `preview` that no test saw:

| Defect                                                                        | How it was found                                            |
| ----------------------------------------------------------------------------- | ----------------------------------------------------------- |
| The duplicate form prefilled `<name> (Copy)`, which its own endpoint rejected | reported by the operator                                    |
| The build identity dialog never showed its release notes                      | running the release and reading the version the API returns |
| Copied work items' images pointed at the source project                       | reading the code, then proving it against real storage      |

The first two now have contract tests. What none of them cover is the class that
produced the original complaint: **how it looks** — whether the bar and the shell
still fit together, whether a strip survives a narrow viewport.

The harness is verified to catch that class: growing the maintenance bar's icon
by four pixels fails all three maintenance stories, on every retry. It is also
verified _not_ to catch something it was originally claimed to — see the note in
`specs/maintenance.spec.ts` about `<main>`, which renders identically whether it
is `h-full` or `min-h-0 flex-1`. Both results came from running it rather than
from reasoning about it, which is the habit this suite is meant to encourage.

## Running it

```bash
pnpm vr            # build the SPAs, bring the stack up, compare
pnpm vr:update     # the same, but rewrite the baselines
pnpm vr:stack      # build and bring the stack up, then leave it running
pnpm vr:soak       # five runs against one stack; a flaky result counts as failure
```

### The weekly soak

`visual-regression` also runs the soak on a schedule, every Monday, and that is
not belt-and-braces. A baseline can encode the date it was recorded -- the
members table did, through the workspace membership row it prints -- and every
run _on that day_ passes. It breaks the following morning, when nobody is
looking, and because this workflow is a required check it then blocks every
merge in the repository until somebody works out why.

That is exactly how the joining-date bomb was found: a single run passed on both
days, and only a soak on a day that was not the day the baselines were taken
made it visible. The weekly run is the cheapest way to meet the next one of
those on a Monday morning rather than in somebody's blocked pull request.

Both go through `scripts/vr.mjs`, and that is the only supported entry point.

### Two halves in CI

The workflow runs the suite as two parallel jobs, `visual (1)` and `visual (2)`,
each with a stack of its own: `pnpm vr --shard=1/2` and `pnpm vr --shard=2/2`.
Playwright divides the stories by number, so a new spec needs no entry anywhere.
The security suite is not divided, because its tests write and run in order; the
first half runs all of it after its stories. The soak is divided the same way.

A job may take 30 minutes on a pull request or a push, and 75 minutes in a soak,
which runs its half of the stories five times.

The required check is still `Visual regression`. It passes only when both halves
passed, or when the pull request changes nothing visual. Each half uploads its
own failures, `visual-regression-failures-1` and `visual-regression-failures-2`,
so when recording new baselines from CI, look in both:

```bash
gh run download <run> --pattern 'visual-regression-failures-*'
```

### Why there is a script instead of a documented command

`apps/web/.env` pins `VITE_API_BASE_URL` to `http://localhost:8000`, and
`apps/web/vite.config.ts` bakes every `VITE_` variable into the bundle at build
time. Inside the VR network that host does not exist, so the app renders its
"didn't start correctly" page — and a baseline captured from _that_ is stable,
green, and worthless. Everything is served from one origin here, so every base
URL must be empty. `scripts/vr.mjs` sets them, and then refuses to run if
either built bundle still contains an absolute URL.

### The trap that eats the stack

This package declares `web` and `admin` as workspace dependencies, so that
`turbo --affected` marks the suite dirty when either changes. The cost of that
edge is not obvious: `check:types` here `dependsOn: ["^build"]`, so **`web#build`
and `admin#build` are in its task graph**. Running any turbo check while the VR
stack is up rebuilds both SPAs with whatever environment is ambient — replacing
the bundles the edge is serving from disk with ones pointed at
`http://localhost:8000`.

The symptom is every story failing on its readiness locator while the stack
looks perfectly healthy, because the application is rendering "Hangar didn't
start correctly". It cost several rounds of confusion before the mechanism was
found, so `src/guards.ts` now asks the edge what it is actually **serving**,
rather than trusting what was on disk when the stack started. That check runs in
`globalSetup` and fails with one line naming the cause.

If you are iterating — stack up, edit a spec, run it — use `pnpm vr:stack` to
bring the stack back after any turbo command.

**Both** bundles, and that word was earned. The check originally looked only at
`apps/web`, and a stale `apps/admin` bundle still calling `http://localhost:8000`
went straight past it -- every console page rendered "Unable to fetch instance
details", which is a perfectly stable thing to photograph. Building by hand and
restarting only the edge skips this check entirely, so generate baselines with
`pnpm vr:update` rather than driving compose directly.

`dotenv` does not overwrite a variable that is already set, which is why
exporting wins over the file. All of these are in turbo's `globalEnv`, so the
build cache key accounts for them and a differently-built bundle is never
restored from cache.

### Whole-pixel capture

`capture()` snaps its target onto a pixel boundary before photographing it, and
that is not cosmetic. The peek panel's session editor sits at y = 398.59 -- the
text above it has fractional line heights -- and Playwright scrolls an element
into view before it photographs it, so that fraction reaches the clip rect.
Rounded corners rasterized across half a pixel have two stable outcomes, and the
peek story picked one or the other in four runs out of ten, with the element's
geometry byte-identical every time. Retries did not help, because each outcome is
stable once chosen; nor did any readiness wait, because nothing was still
loading. Whole-pixel geometry has one rasterization, and the soak is clean on it.

### Deterministic rasterization

Chromium is launched with `--disable-partial-raster`, `--disable-skia-runtime-opts`,
`--run-all-compositor-stages-before-draw`, `--disable-new-content-rendering-timeout`
and `--force-color-profile=srgb`. Without them two stories chose between two
stable renderings of the same pixels: a rounded corner whose curve lands
mid-pixel can be tiled and rastered two ways, and which one appeared varied per
run while the element's geometry was identical every time. Whole-pixel capture
fixed the stories whose target could be moved onto a pixel boundary; these flags
fix the rest, including the one where nothing can be scrolled and `capture()`
warns that it could not snap. After the flags, a five-run soak is clean and each
affected baseline moved by tens of pixels at a maximum channel delta of 1 to 14
-- anti-aliasing, not content.

## Reviewing a baseline change

A changed baseline is a changed file in the diff. That is the whole point of
committing them, and it only works if the diff is actually looked at.

1. **Open the image diff on GitHub.** If you cannot say what changed, the change
   has not been reviewed.
2. **A baseline changes only alongside the code that changed it.** A PR that
   touches nothing but PNGs is either a rebase artefact or a regression being
   waved through.
3. **If the canary moved, stop.** `canary.spec.ts` renders no application code —
   only text, a hairline and a shadow. If it changed, the _environment_ changed,
   and every other diff in the PR is unreadable until that is explained.
4. **`--update-snapshots` never runs in CI.** If CI could rewrite baselines, the
   review would be theatre.

### The one baseline that changes on a schedule

`build-identity-*.png` photographs the release notes, so **preparing a release
changes it**. That is not drift: the dialog's content genuinely changed, the
diff shows exactly which lines, and the number of notes changes the dialog's
height, so there is nothing to mask that would leave the story worth telling.

Run `pnpm vr:update` as part of the release preparation and commit the two PNGs
with the notes. If a release PR is red on `visual-regression` and the only diff
is this dialog, that is the expected path and not a regression — but read the
image anyway, because it is the one moment anybody looks at the release notes
rendered rather than as markdown.

## Determinism

The suite refuses to run outside its pinned container (`src/guards.ts`), and
refuses to run if the container's Playwright differs from `@playwright/test`.
That is what turns font rendering from something to manage into something that
cannot vary — and it is why `snapshotPathTemplate` carries no `{platform}`
segment: exactly one environment is supported, and the path says so.

Tolerance is zero, defined once in `playwright.config.ts`. A tolerance is the
mechanism by which a visual suite becomes noise: it gets raised once during a
flake and never comes back down. `scripts/check-suite-invariants.mjs` fails the
build on an inline tolerance, on `networkidle`, on `waitForTimeout`, on
`fullPage`, and on any screenshot not taken through `capture()`.

The hazards this suite has actually hit, and how each is handled:

| Hazard                                                           | Handling                                                                                                                                                                                                                                                                                                                                                              |
| ---------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| The copy strip polls every 3s                                    | a broker but no celery worker, so `copied`/`total` never move and every poll returns identical JSON                                                                                                                                                                                                                                                                   |
| i18n renders `null` until loaded                                 | `capture()` takes a **mandatory** readiness locator; asserting real content is self-synchronising                                                                                                                                                                                                                                                                     |
| Modals animate for 300ms                                         | `settled()` asserts the finished state rather than sleeping                                                                                                                                                                                                                                                                                                           |
| The bar renders `null` without a notice                          | the seed must produce one, so a silently broken seed fails instead of recording an empty baseline                                                                                                                                                                                                                                                                     |
| Work item numbers follow database history                        | the seed writes `sequence_id` explicitly, so a fresh volume in CI and a re-seed on a developer's machine agree                                                                                                                                                                                                                                                        |
| An element screenshot of a dialog can include the page behind it | the backdrop is 30% opaque (`oklch(0.1482 0.0034 196.79 / 0.3)`), so the corners outside the panel's border radius are seven parts page to three parts backdrop — whether that matters depends on what sits under those corners, so **measure it** by hiding the content and re-photographing the dialog: build-identity's corners moved, duplicate-project's did not |
| A spec writes to the shared stack                                | `fixtures.ts` aborts any non-GET to `/api/` and fails the test that sent it — one write makes every other spec order-dependent, and that reads as flakiness rather than as a state bug                                                                                                                                                                                |
| The API rate-limits anonymous requests                           | every browser shares one address and the sign-in page is unauthenticated, so `ANON_RATE_LIMIT` and `INSTANCE_RATE_LIMIT` are raised for this stack — otherwise 429s arrive in bursts and the app shows its "too many requests" page                                                                                                                                   |
| Hydration is starved under parallelism                           | `workers: 2` and a 60s assertion ceiling, plus `retries: 2` — which cannot mask a pixel regression, since that reproduces on every attempt, as the icon experiment above shows                                                                                                                                                                                        |

### Waiting on the right thing

A readiness locator satisfied by a skeleton gives a stable, beautiful,
meaningless baseline. Two stories here learned it the hard way, and both lessons
generalise:

- The maintenance stories waited on the bar, which arrives long before the work
  items do, and captured a blank content pane. Wait on **seeded content** — the
  names come from the manifest, so the spec and the seed cannot drift.
- The console story waited on "any level-3 heading", which the console's own
  _Unable to fetch instance details_ screen also renders. It recorded that error
  page as the baseline: green, stable, and a photograph of the application
  failing. A readiness locator must be something **the broken state cannot also
  produce** — so it now waits on that page's own description text, and asserts
  the error text is absent.

The console stories learned a third variant, and it is the sneakiest. Their first
readiness locator was the page's own description text -- which turns out to live
in `apps/admin/hooks/use-sidebar-menu/core.ts`, i.e. in the **sidebar**, which
renders before the page has fetched anything. It was not satisfied by a skeleton
or by an error screen; it was satisfied by the furniture around them.

So every console story goes through `consolePage()` in `src/capture.ts`, which
waits for content inside `<main>` and then asserts the `<Skeleton>` placeholder
(`role="status"`, `packages/blocks/src/skeleton/root.tsx`) is gone. Neither the shell nor
the console's "Unable to fetch instance details" screen can satisfy that: the
error screen renders no `<main>` at all.

The general rule: ask what the page looks like when the thing you are testing is
broken, **and what it looks like before it has loaded**, and check that your
locator would not be satisfied by either.

To confirm that guard still holds, block the console's configuration request and
check the story refuses rather than captures:

```ts
await page.route("**/api/instances/configurations/**", (r) => r.abort());
// consolePage(...) must now throw
```

That is a manual check rather than a committed test, because the failure path
costs a full assertion timeout every run.

## The instance console

Nineteen of the baselines are God Mode pages, captured through `<main>` rather
than the viewport. The console sidebar is identical on every one of them, so
putting it inside nineteen images would mean one sidebar tweak touches nineteen
files and review becomes a formality. The sidebar and shell get exactly one
baseline, `god-mode-general`, which is the only console story shot
full-viewport.

Four of the provider pages are inherited from upstream. They are here because
the fork put config-source badges, "this setting would be ignored" refusals and
the secret-field behaviour into the _shared_ console form components (FORK.md
rows 27, 35, 51), so a regression there lands on an upstream page as readily as
on OIDC or SAML.

## Under the production Content-Security-Policy

The edge serves web and admin with the Content-Security-Policy their builds
generated, enforced, plus the default report-only Trusted Types policy
(`scripts/vr.mjs` renders both from the build; space sends its own). An
automatic fixture in `src/fixtures.ts` collects every `securitypolicyviolation`
in the pages of a test and fails it on any, because a refused image or
connection does not always change the screenshot. The browser's own reports to
the API are not used for this: they are sent asynchronously and lost when the
context closes after the screenshot.

The one allowance is for the suite itself: Playwright applies `screenshot.css`
as an inline `<style>`, so that exact text is allowed by hash. Editing the file
changes the hash, which `pnpm vr` recomputes.

## The security suite

`security/` is a second Playwright configuration on the same stack. It serves
every document with the Content-Security-Policy its build generated (space
keeps the one its server sends, enforced on `vr-space`) plus
`require-trusted-types-for 'script'`, both enforced, and fails on any
violation, any Trusted Types error in the page, and any report from the default
policy that it does not expect (docs/trusted-types-plan.md). It covers signing
in through the real forms (web, console, published board), the editor and its
pastes, comments, stickies, a page edited through live, the PDF export, a
published board and the instance console, each twice: with the
default policy observing (`HANGAR_CSP_TRUSTED_TYPES=report`) and sanitizing
(`=enforce`).

`pnpm vr` runs it once (in CI in the first half), after the visual suite, because it writes: work items,
comments, stickies, pages and a published board would otherwise appear in
screenshots. It is not part of the soak. To iterate on it with the stack up:

```bash
podman-compose -f docker-compose-visual.yml run --rm --no-deps vr-playwright \
  npx playwright test -c security/playwright.config.ts
```

A failed test prints `csp-diagnostics`: the violations, page errors and failed
requests the page produced, so a page that never renders says whether the
policy stopped it or it was only slow. Before the first test the suite waits
for the container's IPv6 address to leave duplicate address detection; when it
settles Chromium fails requests in flight with `ERR_NETWORK_CHANGED`.

## Scope

Light theme for everything; dark only where a story uses a semantic token no
existing dark story covers. Theme regressions are token regressions, so the
twenty-eighth dark baseline carries almost no information at linear review cost.

`light-contrast`, `dark-contrast` and `custom` are out of scope, as are
`apps/space` and `apps/live`: the stack runs them for the security suite, but
nothing here photographs them.

## Not part of `pnpm check`

`check` is a pure-Node command that runs anywhere. This suite needs a container
stack and several GB of images, so folding it in would make the repo's fast path
slow and machine-dependent.
