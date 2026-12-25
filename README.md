# BigStyle

Give GTK and Qt apps one look: light or dark, a theme, an accent color, fonts and icons.

![BigStyle's Colors and themes page: light or dark, the accent colors, the intensity, and the first themes](docs/images/bigstyle-light.png)

- One choice reaches GTK 3, GTK 4, Qt 5, Qt 6, the window title bars and
  Flatpak apps, and open apps follow it.
- 52 built-in themes, 26 light and 26 dark, plus the themes you make or import.
- Text stays readable: every text color clears 4.5:1 against the surface it is
  read on, and 7:1 under the system's high contrast.
- `bigstyle restore` puts back the desktop you had before BigStyle.

## Install

BigStyle is in the BigLinux repository, in two packages:

| Package | Contents |
| --- | --- |
| `bigstyle` | the engine, the `bigstyle` command, the GTK 3 module and the translations |
| `bigstylegui` | the window and its desktop entry |

```sh
sudo pacman -S bigstylegui
```

`bigstylegui` brings `bigstyle` with it. Install `bigstyle` alone for the
command line without the window.

BigStyle needs:

- Python 3.14 or newer, PyGObject, GTK 3, GTK 4 and libadwaita
- adw-gtk-theme, the GTK 3 theme BigStyle styles over
- big-qt-theme, the Qt style and the KWin title bars, from the BigLinux
  repository

## Use

Open BigStyle from the menu, or run `bigstyle-gui`. In BigDesktop the same pages are
in Settings, under Background and colors. Each change reaches the desktop as you
make it; there is no Apply button. There are four pages:

- **Colors and themes**: the theme, light or dark, the accent color, how light or dark
  the backgrounds of each scheme are, your own themes, to create, import or
  export, and whether Flatpak apps follow.
- **Windows and buttons**: how buttons stand off the window (the Finish), how the sidebar
  sits beside the content, the window buttons, corners and transparency.
  Blur shows where the compositor has a switch for it. BigDesktop's Settings have
  it, the outline of the window in use and the shadows on their own pages.
- **Letters**: the text size, how sharp letters are drawn, and the interface and
  terminal fonts.
- **Icons**: the icon set, in its light or dark version to match the theme.

To go back, use the Restore button of a group, which shows while that group
differs from how BigStyle comes. Restore Everything to the Default, in the main
menu, puts the theme, accent color, intensity, the settings on Windows and buttons and on Letters
(the outline's color among them) and Flatpak access back to how they come in
BigLinux. It keeps light or dark, your themes, the icon set, and the
compositor's blur, the outline's line and glow, and the shadows. To put back
the desktop you had before BigStyle, run
`bigstyle restore`; [What BigStyle changes](docs/user/what-bigstyle-changes.md)
lists what it covers and what it leaves.

The window keeps each part at 20% transparency or less unless you turn on
Allow more than 20%: past it, text over a busy desktop falls under 4.5:1 in
most themes. Under the system's high contrast every part is opaque.

### From the command line

```sh
bigstyle current
bigstyle set mode=dark accent=teal style=moulded
bigstyle set theme="Catppuccin Latte" transparency=10
bigstyle restore
```

`current` prints the appearance in use, one `key=value` line per setting, and
`set` changes the settings you name, as the window does.
[The bigstyle command](docs/user/command-line.md) lists every key and
subcommand, how to undo a `set`, and how a program gets a palette of its own.

### What else follows the theme

Kate, KWrite and GNOME Text Editor take the theme's colors, unless you chose
another color theme in them. Firefox's title bar buttons take the shape, size
and finish of the window buttons. Under big-compositor, the frames it draws
take the corners, the outline color and the window buttons, and it draws the
shadow of every window and menu, Firefox's and other programs' included.

While big-compositor's Reduce visual effects is on, GTK windows and dialogs go
square, as the frames it draws do; menus, popovers, cards and controls keep
their corners.

Blur behind translucent parts is the compositor's own switch: the Blur row and
`bigstyle set blur=` change the same setting as big-compositor's or KWin's own
settings.

## Help

Report a problem at <https://github.com/biglinux/bigstyle/issues>. Include:

- what you changed, and the app that did not follow;
- the output of `bigstyle current` and `bigstyle status`;
- your session, from `echo $XDG_CURRENT_DESKTOP`.

The user guide is in [docs/user](docs/user/command-line.md).

## Contributing

[CONTRIBUTING.md](CONTRIBUTING.md) says how to run BigStyle from a checkout and
which checks a change must pass. To try the window from source:

```sh
cargo run -p bigstyle-gui
```

## License

[GPL-3.0-or-later](LICENSE).
