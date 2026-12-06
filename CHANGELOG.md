# Changelog

## phenomaton 0.13.7

Fixed
- Linux with Podman (seen on Pop!_OS 22.04 with 3.4.4 and Debian with 5.4.2): the backend did not start,
  the image refusing to run as root. Podman kept the image's own user under `--userns=keep-id` alone; the
  launcher now names the user as well.

## phenomaton 0.13.6

With heptapod 3.15.0, taken from its public release.

Added
- Package-X's `OneLoop.m`, for the `packagex` bundle, with no setup on a Mac: the launcher downloads the one
  file from FeynHelpers' repository on first start (it is not in the image, since only FeynHelpers has its
  author's permission to distribute it), checks it against a pinned sha256 and hands it to the Mathematica
  bridge. `PHENOMATON_PACKAGEX=off` stops the download; a directory uses a copy of your own. The setup tab
  has a Package-X row.

Changed
- heptapod 3.15.0 (was 3.14.23), from `tonymenzo/heptapod`. `ScreenExperiment` is now in its own bundle,
  `screen`, which heptapod serves only when `background_store` names the background libraries' event files;
  the loadouts, the bundle picker and the tools skill list it beside `experiment`.
- Tests and fixtures no longer name private projects; `scripts/public_snapshot.sh` writes the tree for the
  public repository.
