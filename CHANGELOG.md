# Changelog


## v1.18.0 - 2026-12-10
### CHANGED:
- Back up each published library's sounds once, by content


## v1.17.0 - 2026-12-06
### CHANGED:
- Capture the mic controller's wheels from sys/hardware's lock
- Stop capturing the retired TikTok Scraper runtime


## v1.16.1 - 2026-12-06
### CHANGED:
- Docs: farm release now builds; drop the separate farm build step


## v1.16.0 - 2026-12-04
### CHANGED:
- Back up published sound libraries to Dropbox


## v1.15.1 - 2026-11-28
### CHANGED:
- Stop the Dropbox modtime re-upload loop and batch small-file commits


## v1.15.0 - 2026-11-28
### CHANGED:
- Run the Dropbox pushes and recovery helper from a live release


## v1.14.1 - 2026-11-27
### CHANGED:
- Leave Floodgate's Rust build directory out of recovery snapshots


## v1.14.0 - 2026-11-27
### CHANGED:
- Leave rebuildable caches and toolchains out of recovery snapshots


## v1.13.2 - 2026-11-20
### CHANGED:
- Treat Dropbox's plain-text 5xx reply as temporary; install rclone from the .deb


## v1.13.1 - 2026-11-20
### CHANGED:
- Skip temporary Dropbox upload errors instead of failing the sync


## v1.13.0 - 2026-11-20
### CHANGED:
- Back up Manager's library thumbnails with the production tree


## v1.12.0 - 2026-10-27
### CHANGED:
- Point the API capture notes at the 3.12 bundle


## v1.11.1 - 2026-10-27
### CHANGED:
- Update alias path in farm.json


## v1.11.0 - 2026-10-27
### CHANGED:
- Update fd path in farm.json
- Skip the console dashboard's environments in the recovery scan


## v1.10.0 - 2026-10-26
### CHANGED:
- Ship only the compressed database snapshots to Dropbox


## v1.9.1 - 2026-10-25
### CHANGED:
- Run the config snapshot from a root-owned installed copy


## v1.9.0 - 2026-10-25
### CHANGED:
- Keep database offsite sync after Chicago-time backups


## v1.8.0 - 2026-10-25
### CHANGED:
- Remove retired Llama model recovery reference


## v1.7.2 - 2026-10-15
### CHANGED:
- Remove explanatory code comments


## v1.7.1 - 2026-10-13
### CHANGED:
- Accept nanosecond Restic timestamps in retry preparation
- Prepare reviewed incomplete backup for incremental retry


## v1.7.0 - 2026-10-13
### CHANGED:
- Retain private diagnostics for incomplete Restic backups


## v1.6.0 - 2026-10-12
### CHANGED:
- Add guarded external backup drive operator


## v1.5.0 - 2026-10-12
### CHANGED:
- Verify hardened Redis persistence before recovery captures


## v1.4.0 - 2026-10-12
### CHANGED:
- Handle container runtime entries during server recovery


## v1.3.0 - 2026-10-12
### CHANGED:
- Prepare portable encrypted server recovery toolkit


## v1.2.0 - 2026-10-12
### CHANGED:
- Throttle and serialize Dropbox uploads with separate transfer timeouts


## v1.1.17 - 2026-10-03
### CHANGED:
- Preserve RAVE offline runtime artifacts in config backups


## v1.1.16 - 2026-10-03
### CHANGED:
- Capture Riffusion wheels and Python 3.9.19 recovery


## v1.1.15 - 2026-10-03
### CHANGED:
- Capture five additional managed Python recovery bundles


## v1.1.14 - 2026-10-03
### CHANGED:
- Capture InstantMesh locked Python recovery wheels


## v1.1.13 - 2026-10-03
### CHANGED:
- Include Noise Agent locked Python wheels in recovery capture


## v1.1.12 - 2026-10-03
### CHANGED:
- Capture hardware uv recovery wheels from the committed API recipe


## v1.1.11 - 2026-10-03
### CHANGED:
- Capture pinned TikTok runtime recovery artifacts


## v1.1.10 - 2026-10-03
### CHANGED:
- Capture Flood Map wheels and document Python restore validation
- Capture LivePortrait wheels and pinned Python recovery archive


## v1.1.9 - 2026-10-03
### CHANGED:
- Document owner-requested Kitsu retirement and snapshot refresh
- Withdraw Kitsu migration backup capture for application retirement


## v1.1.8 - 2026-10-03
### CHANGED:
- Capture staged Kitsu runtime wheels for recovery


## v1.1.7 - 2026-10-03
### CHANGED:
- Preserve ACE-Step runtime wheels in config snapshots


## v1.1.6 - 2026-10-03
### CHANGED:
- Capture Graphiti runtime recipes and verified wheel bundle


## v1.1.5 - 2026-10-03
### CHANGED:
- Retire obsolete API Conda backup export


## v1.1.4 - 2026-10-02
### CHANGED:
- Back up the private Stable Diffusion service environment safely


## v1.1.3 - 2026-10-02
### CHANGED:
- Use uv restore recipes and stop exporting old Distribution Conda


## v1.1.2 - 2026-10-02
### CHANGED:
- Capture locked ComfyUI and Stable Diffusion recovery artifacts


## v1.1.1 - 2026-10-02
### CHANGED:
- Capture verified API uv recovery artifacts and service drop-ins


## v1.1.0 - 2026-10-01
### CHANGED:
- Remove retired Farmhand notification hooks


## v1.0.0 - 2026-09-23
### CHANGED:
- Version bump (no new commits since last release)

