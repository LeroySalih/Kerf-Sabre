# Kerf Sabre (Kerf) — root rules

Source of truth: `docs/BRIEF.md`. Read it before non-trivial work.

## Ownership
Kerf Sabre is owned by **mr-salih.org** (Leroy Salih's own work and intellectual property, built on his own time with his own Claude subscription, not as part of any job). It may become a product (a free Editor, paid Server features). The product, its code, names and branding carry no school's name: say "Kerf" (Kerf Editor, Kerf Server, Kerf Cutter), use neutral examples (e.g. `westfield-high`), and treat any school's names, lasers and settings as that customer's configuration, never as part of the product.
Product decisions (`docs/PRODUCT.md`): **hosted only** (one multi-school Kerf Server run by mr-salih.org, no self-hosted edition), **one subscription per school**, and the **design Editor is free and open source under AGPL-3.0** (`editor/LICENSE`, `editor/LICENSING.md`); **Kerf Server and Kerf Cutter are proprietary** (`server/LICENSE`, `cutter/LICENSE`), as are the Admin site and Station mode screens that still live in `editor/` until the split. **One code base:** BISAK is one customer school on the same hosted Kerf, never a fork or a special build; anything only BISAK uses today (its lasers and materials) must be a per-school setting any school could use. **One sign-in: the school account (dino-ums).** Sign-up, staff invitations, pupils and classes are UMS's (Leroy, 2026-12-05); Kerf has one "Sign in" button and no sign-up, password or account pages, buttons or links of its own (`docs/AUTH-UMS.md`). Do not add code to the Editor that ties it to one school or makes it need a server for design work, and check a new Editor dependency's licence first (image tracing uses GPL-2.0 potrace, which limits the Editor's licence).

## Components
- **Kerf Editor** (`editor/`): TypeScript PWA. Design mode (pupils) and Station mode (laser PCs).
- **Kerf Server** (`server/`): Python. DXF clean-up, G-code, presets, queue, log collection.
- **Kerf Cutter** (`cutter/`): Python station agent. GRBL serial, camera, logs. Outbound connection only. This is the **Creality Falcon Cutter** (the Admin site and the API kind `creality-falcon` use that name). The GCC Mercury III (station 5) is not GRBL and will be a separate Cutter.
- `shared/`: versioned JSON schemas and API contract. `spike/`: throwaway connectivity spike. `fixtures/dxf/`: real Onshape DXFs.

## Running it
`python3 start.py` (Windows `start.bat`, Mac/Linux `./start.sh`) starts the Server, Editor and a laser connector on one PC on non-clashing ports (`--dev` adds Vite live reload, `--lan` shares on the network). The connector is the pretend Cutter until the real one exists.

## Rules
- Units are millimetres (float) everywhere. Bed space is Y-up, origin = machine origin from the machine profile.
- G-code is absolute: start with `G21` and `G90`. **Never use `G92`.**
- Machine facts (bed size, origin, `$30`, air assist) come from machine profiles, never hard-coded.
- Layer types: Score and Cut (no engraving), plus **Ignore** (dark grey): drawn and saved with the file but never cut, scored, exported to DXF/SVG, sized, fit-checked or put in G-code (`gcode.cuttable` on the server).
- Logs carry pupil IDs, never names. No camera frames in logs. Exception decided by the school (shared 0.2.22): a DINO display *name* (never an email) is stored in `people` and shown to staff of the same school only; it is never logged, never shown to other pupils, and deleted when the pupil is removed.
- Each session edits only its own folder. `shared/` changes need a version bump and a `shared/CHANGELOG.md` entry; only one feature at a time may change `shared/`.
- Production Cutter work is gated on spike results from all four station PCs. Editor and Server work is not.
- Station PCs: no installers, no Claude Code. Deploy as portable folders (embeddable Python + bundled deps + `.bat`). Everything must be debuggable from logs.

## Tests
- Python: `pytest` from the component folder (`server/`, `cutter/`, `shared/`, `spike/`).
- Editor: `npm test` and `npm run build` in `editor/`.
- `scripts/release-test.sh`: everything a release must pass (Server, Cutter, shared and Editor tests, the Editor
  build, then the Docker image on an empty database with a smoke test).
- `scripts/preview.sh`: the preview on coding; `scripts/deploy.sh` (or `./deploy.sh`): the live deploy on dino.ksa
  (back up, pull, build, check; a failed check goes back to the previous image and the database from before).
- `deploy/dino-app.json`: how the dashboard's Add repo sets up the preview and live copies.

## How work moves in this repo (Leroy's rules)

This replaces the old "always commit to main" rule (Leroy, 2026-12-14: Kerf is on the release flow).

1. **You work on your own branch** `claude/<topic>` (a cloud thread's own `claude/...` branch counts), started from an up-to-date `origin/main`.
2. **Every push to a `claude/*` branch shows on the preview, kerf-preview.mr-salih.org, within a few minutes** (the most recently pushed `claude/*` branch; `scripts/preview.sh`, with its own empty data, never the live data). Commit and push often, and after each push tell Leroy it is on the preview, with the branch name and short commit id.
3. **Leroy releases.** When he is happy with the preview he runs the **Release** workflow (Actions tab) with your branch: he approves first, then it merges the branch into main, runs `scripts/release-test.sh`, and if that passes moves `prod`, which goes live on kerf.mr-salih.org (the laser stations connect to it, so a broken release stops cutting in lessons). You never push `main` or `prod`, merge into them, or rebase or force-push anything shared.

- Add or update tests with every change: a fix gets a test that failed before it.
- Work is not finished until it is committed and pushed. Never end a turn with uncommitted changes; if you can't finish, push what you have and say so.
- If your branch falls behind main, merge `origin/main` into it (no rebase) and push, so the preview and the release test what will really ship.
- **The preview is shared, so don't wipe out another thread's work.** Before you push, merge `origin/main` and any unreleased `claude/*` branch whose work is on the preview now and that your work builds on or sits beside. If your push will still replace another thread's unreleased work on the preview, tell Leroy before you push.
- Keep `scripts/release-test.sh` passing: run it (or at least the component tests) before you tell Leroy something is ready, and say which you ran.
- The live data is in the Docker volume `deploy_kerf-data` (compose project `deploy`): never `docker compose down -v`, `--remove-orphans` or a volume prune on the live server, and don't rename the project or the volume.
- Never commit secrets: `.env` files, keys, tokens, passwords. No real pupils' names or data in tests or fixtures.

## Branches and commits

- Branch name `claude/<topic>`: 2 to 5 lowercase hyphenated words saying what the change is for (`claude/fix-safari-export`). A cloud thread uses the `claude/...` branch it was given. One branch per piece of work, because Leroy releases a whole branch.
- Commit messages: one plain summary line saying what changes for users (about 70 characters, no full stop), a blank line, then why and which tests you ran.
- After each push, tell Leroy: "On the preview: `<branch>` at `<short sha>`", what changed and which tests ran. He can give that sha to the Release workflow, so tell him the new one if you push again after saying it is ready.
- No pull requests into `main` or `prod`: the Release workflow merges your branch itself.
- If a push is refused (rulesets, hooks), stop and tell Leroy what was refused. Never get round it.

The full guide, and the other documents for agents, are at https://dashboard.mr-salih.org/public/ (no sign-in needed).
