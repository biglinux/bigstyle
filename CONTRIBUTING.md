# Contributing to BigStyle

This file says how to run BigStyle from a checkout, which checks a change must
pass, and where each part lives. What BigStyle does for a user is in the
[README](README.md).

## Where things live

```text
packages/core/          the engine, the `bigstyle` command and their tests
crates/bigstyle-ui/     the settings pages, a Rust library that talks to the `bigstyle` command;
                        BigDesktop shows the same pages in its Settings
crates/bigstyle-gui/    the GTK 4 window, `bigstyle-gui`, which shows them on any desktop
packages/gtk3-module/   the GTK 3 module: reloads the stylesheet live, asks for blur, and under
                        big-compositor gives windows its corners and a transparent band in
                        place of their shadow
data/                   the desktop entry, the AppStream metadata, the icon and the user units
po/                     the window's translations
pkgbuild/               the PKGBUILD
docs/user/              the command line, and what BigStyle changes on a desktop
docs/                   theming notes for whoever edits the generators
tools/theme_matrix/     the cross-toolkit renderer
```

The pages never read or write BigStyle's files: they ask `bigstyle current
--json`, `themes --json` and `icon-sets --json`, and change settings with
`bigstyle set`. What only one desktop has (its wallpaper, its compositor's
options) belongs to that desktop, not to these pages.

## Run from a checkout

You need Python 3.14 or newer, PyGObject, GTK 3, GTK 4, libadwaita, the
Wayland protocols, a C compiler and Rust. The window runs the `bigstyle`
command it finds on `PATH`:

```sh
cargo run -p bigstyle-gui
```

> [!WARNING]
> The window and `bigstyle apply`, `set` and `restore` change the desktop you
> run them on. Point `HOME`, `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and
> `XDG_STATE_HOME` at an empty folder, in a session of its own, unless you mean
> to restyle your own desktop.

The command line runs from the source tree too:

```sh
PYTHONPATH=packages/core/src python3 -m bigstyle.cli --help
```

`python -I` ignores `PYTHONPATH` and runs the installed copy instead.

## Check a change

Run the whole gate before you send a change; CI runs the same steps in
`.github/workflows/ci.yml`.

```sh
ruff check .
ruff format --check .
mypy -p bigstyle
make -C packages/gtk3-module
pytest -q
cargo fmt --check
cargo clippy --workspace --all-targets --config 'build.warnings="deny"'
cargo test --workspace
```

A test that needs a display skips itself until you ask for the rendered
suites.

### Rendered suites

The rendered suites draw real windows and read their pixels: a string check
cannot tell a selector that styles nothing from one that styles the wrong node.
They run only with `BIGSTYLE_CONTRACT_DISPLAY=1`, on a display of their own,
never the one you work on.

Unset `XDG_CURRENT_DESKTOP` for them. In big-compositor's session the GTK 3
module gives GTK 3 windows the compositor's corners and takes their shadow,
which the suites do not expect.

```sh
env -u XDG_CURRENT_DESKTOP BIGSTYLE_CONTRACT_DISPLAY=1 GTK_A11Y=test pytest -q
```

CI runs lint, types, the unit tests, the GTK contract and toolbar galleries and
the window's display tests
(`BIG_RUN_UI_SMOKE=1 cargo test --workspace -- --include-ignored`), except
`active_window_reads_bigstyle`, which needs a session with a keyboard. The
galleries measure pixels as a Wayland session draws them, so CI starts a
headless Mutter for them (`.github/workflows/ci.yml`); under Xvfb, an X11
display, their measurements do not hold.

CI runs no other rendered suite. The GTK 3 module's display tests and the other
rendered tests in `packages/core/tests` run only where you start them. Before you open a pull
request, run them all with the `env -u XDG_CURRENT_DESKTOP` command above, on a
display of their own.

The GTK 3 module's blur tests and `test_background_effect.py` need a Wayland
display (`WAYLAND_DISPLAY`) and skip without one. The tests that follow the
compositor's blur switch while a window is open also need that display to be
big-compositor's, with `BIGSTYLE_COMPOSITOR_CONFIG` naming the `config.toml` it
reads; without it they skip.

## Debug the blur

The GTK 3 module prints what it asks of the compositor when
`BIGSTYLE_BLUR_DEBUG` is set. Start the program from a terminal:

```sh
BIGSTYLE_BLUR_DEBUG=1 gtk3-widget-factory
```

Each line starts with `bigstyle-blur:`: the settings read from `blur.ini`,
whether the compositor offers blur, and each region or shape asked for, with
its corner radius.

## Measure the themes across toolkits

`tools/theme_matrix` renders one window in GTK 3, GTK 4, Qt 5 and Qt 6 for every
theme and finish, and measures the colors and the text contrast it painted.
`tools/theme_matrix/apps.py` opens real programs (Nautilus, Text Editor, Thunar,
Nemo, Dolphin, Kate and others) under each theme, switches themes while they
run, and reports stock toolkit colors showing through and live repaints that
differ from a fresh start. It needs a big-qt-theme Qt 6 build and runs in a
nested KWin session with a session bus of its own, so no window reaches your
desktop. KWin draws into memory and exits with the command's status:

```sh
dbus-run-session -- kwin_wayland --virtual --width 3840 --height 2160 \
  --exit-with-session="tools/theme_matrix/apps.py OUT --qt6-build BUILD --case light:flat"
```

`--case THEME[:FINISH]` repeats; `--audio-converter DIR` adds
big-audio-converter from its `usr/share/biglinux`.

The notes in [docs/theming-practices.md](docs/theming-practices.md) and
[docs/gtk3-theming-guide.md](docs/gtk3-theming-guide.md) explain how the
generators reach each toolkit and how to measure a change.

## Translations

The window's strings are translated with gettext in `po/`. A new source file
that holds translatable strings goes in `po/POTFILES.in`. The desktop entry
carries its translations in its own lines, such as `Comment[pt_BR]`.

After a change to the window's strings, extract them again from the files
`po/POTFILES.in` lists, merge them into each language and check the result,
from the top of the checkout:

```sh
xgettext --files-from=po/POTFILES.in --language=Rust --keyword --keyword=tr \
  --from-code=UTF-8 --no-wrap --sort-by-file --add-location=file \
  --package-name=BigStyle --output=po/bigstyle.pot
msgmerge --update --backup=none po/pt_BR.po po/bigstyle.pot
msgfmt --check --output-file=/dev/null po/pt_BR.po
```

`msgmerge` marks a changed string fuzzy, which the window shows in English
until it is translated again.

## Build the packages

```sh
cd pkgbuild && makepkg
```

The PKGBUILD builds the default branch from GitHub, not your checkout, and
versions it by the date and time of the build, as other BigLinux packages
are. It makes two packages: `bigstyle`, the engine, the command, the GTK 3
module and the translations of the pages, and `bigstylegui`, the window.

## Commits

Write one logical change per commit, with a subject in the imperative under
72 characters.
