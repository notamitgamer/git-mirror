<p align="center">
  <img src="https://github.com/notamitgamer/git-mirror/blob/main/assets/logo.png?raw=true" alt="Git Mirror Logo" width="128">
</p>

<p align="center">
  <a href="https://github.com/notamitgamer/git-mirror/blob/main/LICENSE">
    <img src="https://img.shields.io/github/license/notamitgamer/git-mirror" alt="MIT License">
  </a>
</p>

# git-mirror

A fast, fully static mirror of a GitHub account's public repositories, styled after
[Forgejo](https://forgejo.org) / [Codeberg](https://codeberg.org). There is no server and no database: every page
is built ahead of time and served from GitHub Pages. Anything that needs the live GitHub (editing, replying,
starring, downloading release files) links there.

Live at **https://git.amit.is-a.dev** · Jump to [using the site](#using-the-site) or
[deploying your own](#fork-and-deploy-your-own).

## What you get

* **Home:** two tabs. *Overview* has the profile, contribution graph, pinned repositories, recent commits and the
  profile README. *Repositories* lists everything, with language and fork filters.
* **Repositories:** files with syntax colours, Markdown preview, commits and diffs, branches, contributors and
  deployments.
* **Tags and releases:** a page per tag with notes, tag, commit and downloads.
* **Issues and pull requests,** with comments and reviews, as they were at build time.
* A small link preview card per repository in the site's theme, with buttons on Discord ([component embeds](https://docs.discord.com/developers/link-previews/component-embeds),
  no bot needed). Cards use the default theme.
* Search, 16 themes, install as an app, offline reading and an Atom feed.

## Using the site

| To | Do this |
|---|---|
| Search repositories and files | Press `/` or use the search box |
| Jump to a file in a repository | Press `t` on a repository page |
| Move through search results | `↑` `↓`, then `Enter`; `Esc` closes |
| Link to lines in a file | Click a line number; for a range, add `#L10-L20` to the address |
| Wrap long lines | *Wrap* above the file |
| Change the theme | Theme button in the top bar (remembered in your browser) |
| Switch branch | Branch picker on the repository page |
| Find an issue or pull request | Search by title or label on the Issues or Pull requests tab |
| Install as an app | *Install* button where offered; on iPhone and iPad, *Share → Add to Home Screen* |
| Follow new commits and releases | Subscribe to `/feed.xml` |
| See when it was last built | *Build info* in the footer |

Pages you have already opened stay readable offline.

## How it works

`build.py` is the whole generator (`git` + Python):

1. Lists the account's public repos through the GitHub API and skips the excluded ones.
2. Keeps a shallow bare clone of each (`--depth 200`, all branches and tags) and fetches updates incrementally.
3. Fetches releases, issues, pull requests, contributors, deployments and profile details from the GitHub API.
4. Renders every page itself, plus a search index, a sitemap and the feed.
5. Re-renders only repos whose HEAD, refs or GitHub metadata changed (or all of them when `build.py` changes);
   everything else is copied from the cache.
   A repo that fails to sync keeps serving its last good copy, and the failure shows up as a workflow warning
   instead of silently disappearing.

The workflow (`.github/workflows/main.yml`) runs on every push, on an hourly schedule, on manual dispatch and on a
`mirror-refresh` repository dispatch, then deploys `site/` to GitHub Pages.

GitHub's schedule is best-effort and can be hours late. The live site above is therefore also triggered every
30 minutes by an external scheduler ([cron-job.org](https://cron-job.org)), which sends a `POST` to
`https://api.github.com/repos/<owner>/<repo>/actions/workflows/main.yml/dispatches` with the body `{"ref":"main"}`
and an `Authorization: Bearer <token>` header (fine-grained token, this repository only, *Actions: Read and write*).

## Front end

* **Themes:** Noir Pink (default), Sharp Dark (blocky, square corners), GitHub Dark and Light, Rosé Pine (with Moon and Dawn), Catppuccin (Mocha,
  Macchiato, Frappé, Latte), Tokyo Night, Nord, two colour-blind friendly themes, High contrast and "Follow system".
  Add one in `assets/themes.json`. Every color is listed on the site's `/~themes/` page. Noto Sans (UI) and JetBrains Mono (code), served from the site; no frameworks.
* **Instant navigation:** links are prefetched and pages swap in place, while back/forward, new tab and
  browsing without JavaScript still work.
* **Reading:** copy buttons on code blocks, contents lists on long READMEs, GitHub alerts (`[!NOTE]`, `[!TIP]` and
  so on), emoji shortcodes, file type icons and `#12` / `@user` links.
* **Phones:** tables, code and diffs scroll inside their own boxes, so the page never scrolls sideways.

## Layout of the site

```
/                        Overview            /~repos/                  repository list
/<repo>/                 code and README
/<repo>/tree/<dir>/      folder              /<repo>/blob/<file>/      file
/<repo>/commits/         history             /<repo>/commit/<sha10>/   diff
/<repo>/branches/        branch list         /<repo>/branch/<name>/    another branch
/<repo>/tags/            tag list            /<repo>/tag/<name>/       one tag
/<repo>/releases/        releases
/<repo>/issues/          issues              /<repo>/issues/<n>/       one issue
/<repo>/pulls/           pull requests       /<repo>/pulls/<n>/        one pull request
```

In branch and tag addresses, a `/` in the name is written as `~`.

## Fork and deploy your own

No files to edit.

1. **Fork** this repository.
2. **Turn on Pages:** *Settings → Pages → Source: GitHub Actions*.
3. **Turn on workflows:** open the *Actions* tab and enable them (GitHub keeps them off on every fork).
4. **Start the first build:** *Actions → Build & Deploy Git Mirror → Enable workflow* if asked, then *Run workflow*.

The site appears at `https://<you>.github.io/git-mirror/` (or at the root for a `<you>.github.io` repository or a
custom domain) and is then rebuilt on every push and on GitHub's schedule (see above for exact timing). It mirrors the fork owner's public repositories.

### Settings (all optional)

Add them under *Settings → Secrets and variables → Actions → Variables*, then run the workflow.

| Variable | What it does | Default |
|---|---|---|
| `MIRROR_USER` | Account to mirror | the repository owner |
| `MIRROR_EXCLUDE` | Repositories to leave out, comma separated (this one is always left out) | none |
| `MIRROR_BASE_URL` | Address of the site | detected from Pages |
| `MIRROR_BRANCHES` | Extra branches browsable per repository | `10` |
| `MIRROR_THEME` | Default theme, by its `id` in `assets/themes.json` | `noir-pink` |
| `MIRROR_REBUILD_NOTE` | Timing text on the home page | `rebuilt automatically` |

For a custom domain, set it under *Settings → Pages* and run the workflow once.

GitHub Pages sites are limited to **1 GB**. Each run prints the size (`SITESIZE` in the build log) and warns above
800 MB. If you get close, exclude the largest repositories or lower `MIRROR_BRANCHES`.

## Running unattended

* Tests (`tests/test_site.py`) run before any untested commit is deployed. They use made-up data.
* If a build fails, the last good site stays online and an issue named *Mirror build is failing* is opened; it closes
  itself once a deploy succeeds.
* The home page shows a warning if it has not been rebuilt for two days.
* Python packages are pinned. If the external trigger's token expires, GitHub's own schedule still updates the site,
  just less often.

## Archive (optional)

`archive.py`, run every 6 hours by `.github/workflows/archive.yml`, backs up your repositories into a **private**
[Hugging Face bucket](https://huggingface.co/docs/hub/storage-buckets): full history as a `git bundle`, release
notes, issues and comments as JSON, and release files. It only adds files, so earlier copies survive a deleted or
force-pushed repository. It refuses to upload to a public bucket.

To turn it on:

1. Create a private bucket.
2. In the bucket's settings, add a *Trusted Publisher*: provider *GitHub Actions*, your `git-mirror` repository,
   branch `main`, workflow `archive.yml`, with *Read-only* **unchecked**. No token or secret is needed.
3. Add the repository variable `ARCHIVE_BUCKET` (`owner/name`) under *Settings → Secrets and variables → Actions*.

`ARCHIVE_EXCLUDE` skips repositories. Without a bucket the workflow does nothing.

The site gets a **Backups** tab (storage used and left, per-repository copies, runs and incidents), read from a small
report the workflow publishes on the `status` branch. Set `ARCHIVE_LIMIT_GB` if your storage limit is not 100 GB.

**Private repositories** are included when the secret `ARCHIVE_GH_TOKEN` holds a fine-grained token for all your
repositories with read-only *Contents*, *Issues* and *Pull requests*. Their names are kept out of the logs and the site.

Restore with `curl -fsSL <your site>/restore.py | python3 - <name> [YYYY-MM-DD]` (it asks for an access token the first time), or download a bundle and run `git clone <file>.bundle`. Not included: Git LFS files, wikis, PR review
summaries, repository settings and secrets.

## Run it locally

Needs Python 3.12 and `git`.

```bash
pip install -r requirements.txt
GH_TOKEN=<any token>   python build.py        # token is optional but avoids the 60 req/h API limit
python -m http.server -d site 8000
```

To run the tests:

```bash
pip install -r tests/requirements.txt
python -m playwright install chromium
python tests/test_site.py
```

Configuration is by environment variable: `MIRROR_USER`, `MIRROR_EXCLUDE` and the other variables above, plus
`MIRROR_DEPTH` (commits cloned per branch, default `200`; local runs only).

## Limits

* Private repositories are never included.
* Only the newest 50 commits per branch get a diff page, plus tagged commits; older history links to GitHub.
* Files larger than 300 KB are not rendered, and files over 150 KB are shown without syntax colours.
* The default branch plus the 10 most recently updated branches are browsable (`MIRROR_BRANCHES`); older ones link
  to GitHub. File search covers the default branch.
* Files are not browsable at a tag; its page offers source downloads from GitHub.
* Releases: newest 30 per repository.
* Issues and pull requests: newest 300 of each by update. PR file diffs are on GitHub.
* Everything is as of the last build, including stars, issues and download counts.
* "Last commit" columns come from the cloned history, so files untouched for more than 200 commits show none.

`cdn-sync.yml` pushes the original repository to its CDN and is skipped on forks.

## License

MIT, see `LICENSE`.
