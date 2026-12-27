## 1.0.15

## Fixed

- Improved recovery of interrupted downloads and verified local media through Resume now.
- Added guarded conflict handling that retains a backup of the previous destination.
- Improved recovery of legacy media and reconstruction of missing publication checkpoints.
- Fixed chapter metadata preservation during recovery and validation of chapter timing and titles.
- Added job-scoped cleanup of recognised temporary artifacts after verified completion.
- Preserved recoverable data on interruption, pause and publication failure.
- Improved recovery of job-owned temporary uploads and cleanup of quarantined partial files after successful completion.
- Improved recovery status messages and retained SHA-256 publication verification.

Conflict backups and unrecognised artifacts are retained deliberately. Existing completed jobs are not migrated or reprocessed automatically.

## 1.0.14

### Fixed

- Retry temporary network publication failures without
  downloading an already finalized local MKV again.
- Limit automatic publication retries to three attempts
  with a five-minute interval.
- Reuse eligible existing video and audio streams when
  explicitly resuming an unfinished legacy job.
- Finalize recovered media locally using stream copying.
- Restore the selected chapter metadata during recovery.
- Validate recovered media duration, stream types and
  chapter metadata before publication.
- Preserve existing source files and destination files.
- Report publication progress in actual transferred bytes.
- Improve publication-stage messages and worker error logging.
- Enable explicit yt-dlp progress reporting.

### Compatibility

- No migration or reprocessing of completed downloads.
- Preserve the existing application slug and job history.
- Preserve the existing Resume now action.
- Preserve manually authored subtitle selection.

### Known limitations

- Network storage integrity failures can still prevent completion.
- Existing conflicting destination files are preserved and
  are not automatically overwritten or removed.
- Legacy recovery requires identifiable, usable media streams.
- Jobs with requested subtitles may require a new download
  when safe recovery cannot preserve those subtitles.
- Full YouTube, network storage and installed runtime tests
  were not run for this release.

## 1.0.13

### Fixed

- Download and finalize MKV files in persistent local staging.
- Verify network publication using SHA-256 before and after
  exposing the final destination file.
- Prevent existing destination files from being overwritten.
- Retain finalized local media after publication failures.
- Persist publication checkpoints in the existing job history.
- Integrate publication retry with the existing Resume now action.
- Support legacy failed job states in Resume now.
- Schedule bounded recovery after HTTP 416 range errors.
- Preserve rejected partial files in local quarantine.
- Check estimated local staging space before downloads.
- Create destination folders during normal processing.
- Monitor locally staged partial downloads.
- Improve Pause state handling during worker processing.
- Clean up verified local MKV files after successful publication.
- Preserve additional subtitle sidecars in local staging.

### Compatibility

- Preserve the existing application slug and configuration.
- Preserve the existing job history schema and preferences.
- Preserve manual subtitle selection and chapter workflows.
- Preserve the existing Resume now button.

### Known limitations

- Network storage integrity failures may prevent completion.
- Legacy files without trusted checksums are not automatically
  accepted as completed or overwritten.
- Legacy partial downloads may require a fresh transfer.
- Additional subtitle sidecars are retained locally when their
  embedded status cannot be confirmed.
- End-to-end runtime regression, YouTube and network storage tests,
  Docker build and DEV installation were not run for this release.

## 1.0.12

### Added

- Live comment retrieval progress using actual yt-dlp events.
- Separate retrieved and uniquely checked comment counters.
- Live discovered setlist counts.
- Cumulative elapsed time during continuous comment searches.

### Improved

- Comment search completion and stopping feedback.
- Search control states after reaching the configured limit
  or receiving no further comments.
- Plain integer counters without locale-specific grouping.

### Architecture

- Separate JavaScript, CSS and HTML files.
- Relative frontend asset routing through Home Assistant Ingress.
- Preserved Python backend and existing API functionality.

### Compatibility

- Preserved the yt_concert_forge application slug.
- Preserved persistent data structure and preferences.
- Preserved the 500-record history storage limit.
- Preserved the 100000 comment search ceiling and 1000 step.
- Restored production download and scheduling permissions.
- Preserved manually authored subtitle support.

### Validation

- Offline logger and completion-condition tests passed in DEV.
- Manual DEV acceptance confirmed by the maintainer.
- Stable runtime installation and download verification remain pending.

## 1.0.11

### Technical rebranding

- Renamed the production app slug and source directory to `yt_concert_forge`.
- Renamed the GitHub repository to `ha-yt-concert-forge`.
- Existing installations require explicit data migration; no automatic deletion or migration.


### Final rebranding

- Updated Home Assistant sidebar and repository branding.
- Replaced banner, icon and logo; added a labelled example UI.
- Expanded stored job history from 200 to 500 records.
- Updated production defaults, comment search labels and documentation.
- Preserved application slug, repository URL and storage schema.
- Video Search expansion is no longer planned.


### Changed

- Rebranded YTDL Manager to YT Concert Forge.
- Updated the application name displayed in Home Assistant.
- Updated the web interface and project documentation.
- Clarified the application's focus on concert downloading,
  chapter extraction and live music archiving.

### Compatibility

- Preserved the existing application slug: `ytdl_manager`.
- Preserved the existing repository URL.
- No queue or configuration migration is required by this release.
- Existing API endpoints and storage structure remain unchanged.

## 1.0.10

- Expand chapter parsing for title-first and timestamp-first lists, numbered entries, hour timestamps, ranges and mixed whitespace.
- Normalize Unicode and mixed line endings, validate chapter order and remove duplicate starts.

## 1.0.9 Stable
- Recognize numbered chapter titles followed by timestamps in parentheses.

## 1.0.8 Stable
- Normalize embedded chapter timestamps from video metadata and prefer richer validated chapter sources.

## 1.0.7 Stable
- Parse multiple chapter timestamps on a single line.

## 1.0.6 Stable
- Recognize chapter timestamps after track titles in YouTube comments.

## 1.0.5 Stable
- Comment search limit: 100,000.
- Comment search increment: 1,000.

## 1.0.5-dev
- Increase comment search ceiling to 100,000, in increments of 1,000.

## 1.0.4 Stable
- Reliable YouTube-only MKV downloads, manually authored subtitles, retry/resume and persistent stage history.

# Changelog

## [1.0.3-dev] - Unreleased
- Preserve queued tasks on restart.
- Save exact final MKV size in bytes, with displayed MB derived from the file.
- Development only; stable release is unchanged.



## [1.0.2] - 2026-11-24

### Reliability
- Improve monitoring of free disk space while downloading, with a critical-space safeguard.
- Smooth reported transfer speed and ETA across video and audio downloads.
- Keep aggregate progress from moving backwards between separate streams.
- Add clearer messages for common source, format, network, storage and processing errors.

### Verification
- Add a separate read-only diagnostic script for queue, retry, timezone, chapters and subtitle fallback checks.
- End-to-end tests of restart/resume, multi-site downloads, comments, subtitles and scheduled execution remain open in GitHub Issues until verified.

## [1.0.1] - 2026-11-24
- Use the Home Assistant timezone instead of a fixed timezone.
- Expand single-video yt-dlp site support, chapter handling, comment controls and subtitle fallback.

## [1.0.0] - 2026-11-22
- Initial public release.

## 1.0.4-dev (unreleased)
- Accept YouTube video URLs only; reject other providers.
- Request MKV remux for single-stream and merged downloads.
- YouTube challenge, Deno compatibility, retry, metadata and HAOS isolation still require acceptance tests.
- Video Search remains deferred to 1.1.0.

### 1.0.4 reliability validation
- Retry only classified transient failures; preserve existing retry scheduling and partial downloads.
- Verify final output with FFprobe: Matroska container and both audio/video streams before completion.
- Added deterministic tests for retry classification and FFprobe validation contract.
- Still requires actual container/HAOS E2E and manual acceptance before stable release.
- Fix 1.0.4 Docker build by removing the Search-only search_engine.py COPY instruction.
- Add guarded progress/ETA and destination disk-reserve helpers with adaptive boundary tests; runtime wiring and UI acceptance still pending.
- 1.0.4-dev: safer folder creation, existing-file status, actual MKV subtitle track reporting and clearer queue controls.
- 1.0.4-dev: safe folder creation, duplicate status, actual subtitle tracks, Pause/Delete from queue and Schedule time labels.
- 1.0.4-dev: remove newly created external subtitle sidecars only after FFprobe confirms embedded subtitles; preserve historical sidecars and failed-download files.
- 1.0.4-dev: persist observed worker stage transitions in job history and show them in Download Manager even when UI polling misses brief stages.
- 1.0.4 release candidate: prevent premature Processing stage before Downloading; persist only observed stage transitions.
