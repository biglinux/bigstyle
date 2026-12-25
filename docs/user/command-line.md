# The `bigstyle` command

`bigstyle` reads and changes the same appearance the BigStyle window shows. It
comes in the `bigstyle` package; `bigstyle-gui`, the window, comes in
`bigstylegui`. Every subcommand prints its options with `--help`.

## Read the appearance in use

```sh
bigstyle current
bigstyle current --json
bigstyle current --defaults
bigstyle status
bigstyle status --json
```

`current` prints one `key=value` line per setting; `--json` prints one JSON
object with the same keys. `--defaults` prints what a new desktop starts with,
for the keys BigStyle has a value for. `current` also prints `blur` where the compositor has a
blur switch, and in big-compositor's session its outline and shadows (see the
tables below).

`flatpak` is what you want, not what is granted yet: it reads `true` before the
first change, which grants it, until you turn it off.

`status` says whether a BigStyle theme is applied. With `--json` it prints
`{"state": "..."}`, where the state is one of:

| State | Meaning |
| --- | --- |
| `not-applied` | BigStyle has not changed this desktop, or `restore` undid it |
| `applied` | a theme is applied, and `restore` can put back the desktop from before |
| `recovery-needed` | an apply or a restore was interrupted; the next change writes over it, and `restore` puts back the desktop from before BigStyle |

## Change one setting

```sh
bigstyle set mode=dark
bigstyle set theme="Catppuccin Latte" accent=teal corners=round
bigstyle set style=moulded transparency=10 blur=true
```

`set` changes what you name and keeps everything else, as the window does. It
applies at once and prints the keys that changed. These are the keys `current`
prints and `set` takes:

| Key | Values |
| --- | --- |
| `theme` | a theme's name, in any letter case; it brings its own scheme |
| `mode` | `light` or `dark`: moves to the theme's sibling in that scheme |
| `light_intensity`, `dark_intensity` | `soft`, `normal`, `strong`: how light the light themes and how dark the dark themes are |
| `accent` | `theme` (the theme's own), `blue`, `teal`, `green`, `yellow`, `orange`, `red`, `pink`, `purple`, `slate`, or `#rrggbb`; `current` prints `custom` for a color without a name |
| `accent_color` | the accent in use, as `#rrggbb`; printed by `current` only |
| `style` | `flat`, `tonal`, `soft`, `moulded`, `glazed`: how buttons stand off the window (Finish in the window) |
| `layout` | `integrated`, `floating`, `layers`: how the sidebar and the content sit against each other |
| `window_buttons` | `circle`, `square`, `icon`, `integrated`: the shape of the minimize, maximize and close buttons |
| `window_button_size` | `small`, `normal`, `large` |
| `corners` | `square`, `soft`, `round`, `very-round` |
| `transparency` | `0` to `100`: percent of the desktop seen through every part |
| `transparency_window`, `transparency_headerbar`, `transparency_sidebar`, `transparency_menus` | `0` to `100`, one part at a time; the header bar and the sidebar at most as transparent as the window |
| `blur` | `true` or `false`: the compositor's own blur switch, only under big-compositor or KWin |
| `text_size` | `normal`, `large`, `larger`, `largest` (10, 12, 14 and 16 points) |
| `text_points` | `6` to `24`: the same size in points, in tenths |
| `font` | the family of windows and menus, an installed one |
| `document_fonts` | `true` or `false`: also in documents and pages that name no font |
| `monospace_font` | the family of terminals and code, an installed one |
| `monospace_points` | `6` to `24`, in tenths; `text_size` and `text_points` move it along |
| `smoothing` | `true` or `false`: smooth the edges of letters |
| `hinting` | `none`, `slight`, `medium`, `full`: how letters fit the screen's pixels |
| `subpixel` | `none`, `rgb`, `bgr`, `vrgb`, `vbgr`: the order of the screen's colored stripes |
| `font_dpi` | `96` to `192`, or `screen` for the screen's own |
| `icons` | an installed icon set, such as `Papirus`; `current` prints it empty when none is named |
| `flatpak` | `true` or `false`: Flatpak programs may read the style; until you turn it off, a change grants it and prints `flatpak=true` |
| `flatpak_refused` | the paths your Flatpak permissions refuse, where they refuse one; printed by `current` only |
| `flatpak_grantable` | beside it, whether `flatpak` can be `true` all the same; printed by `current` only |

Every built-in theme has a sibling in the other scheme, so `mode=` moves
Catppuccin Latte to Catppuccin Mocha. A theme you made has none and moves to
Big Claro or Big Escuro.

`transparency` sets the header bar, the sidebar, the content and the menus to
one level, and `current` prints the most transparent of them. Past 20%, text
over a busy desktop falls under 4.5:1 contrast in most themes; the window
allows that only on request, the command line always.

`blur` changes the switch the compositor's own settings change:
`[effects] blur` in big-compositor's `config.toml`, or KWin's blur effect. While
big-compositor's key is unset, the compositor decides by its renderer and
`current` prints what it decided.

In big-compositor's session, `current` prints and `set` changes its outline
and shadows too, the `[decorations]` keys its own settings change, under the
same names. Where its file sets none, `current` prints the compositor's
default. Elsewhere `set` refuses them.

| Key | Values |
| --- | --- |
| `effects_reduced` | whether "Reduce visual effects" holds the blur, the glow and the shadows off; printed by `current` only |
| `outline_color` | `#rrggbb`, or `accent` to follow the accent |
| `outline_width` | `0` to `8`: pixels of the line around the window in use |
| `outline_width_inactive` | `0` to `8`, for the other windows, without a glow |
| `outline_glow` | `true` or `false`: a glow in the line's color, around it, or alone at width 0 |
| `outline_glow_size` | `2` to `32`: how far the glow reaches, in pixels |
| `outline_glow_opacity` | `10` to `100`: how strong the glow is, in percent |
| `shadow_size` | `0` to `48`: how far the shadow of the window in use reaches, in pixels |
| `shadow_size_inactive` | `0` to `48` for the other windows, or `same` to reach as far as the window in use's |
| `shadow_strength` | `0` to `200`: percent of libadwaita's window shadow |
| `shadow_strength_inactive` | `0` to `200`, for the other windows |
| `shadow_color` | `#rrggbb`, or `theme` for the scheme's own shade |
| `menu_shadow_size` | `0` to `48`: how far a menu's shadow reaches, in pixels |
| `menu_shadow_strength` | `0` to `200`: percent of libadwaita's popover shadow |

While the compositor's "Reduce visual effects" is on, it draws no shadow and
no glow whatever these say.

## Back to the defaults

```sh
bigstyle reset
bigstyle reset corners text_points
```

`reset` puts back what a new desktop starts with: the keys named, or, without
one, the default theme of the scheme in use and every key
`current --defaults` prints but the compositor's own (its blur, the outline's
line and glow, and the shadows). The icon set and your themes stay. What cannot go back,
such as a font that is not installed or Flatpak access your permissions refuse,
stays as it is, and a warning says why. A text size that goes back takes the
terminal font toward its own default, never past it.

## Undo a `set`

A key already at its value changes nothing, so setting back the values
`current` printed before undoes a `set`, with these limits:

- `current` prints corners as the nearest named step. A radius between the
  steps, from a theme file, comes back as that step.
- A theme edited since is worn as it is saved, not as it was.
- An accent without a name prints as `accent=custom`; set it again with the
  color `accent_color` printed.
- `icons` takes only an installed set. When `current` printed it empty,
  `set` cannot put that back.

`bigstyle restore` puts back the whole desktop from before BigStyle was first
used; [What BigStyle changes](what-bigstyle-changes.md) lists what it covers.

## Apply, preview and restore a whole theme

```sh
bigstyle preview --variant dark
bigstyle preview --profile theme.json --json
bigstyle apply --variant dark
bigstyle apply --profile theme.json
bigstyle validate theme.json
bigstyle restore
```

`--variant light` and `--variant dark` name Big Claro and Big Escuro, the
default themes. `--profile` reads a theme file: a JSON document with
`"schema_version": 1`, as the window's Export writes. `validate` checks such a
file and prints its name.

`preview` lists the files and desktop settings an `apply` would change, and
changes nothing. With `--json` it prints one object: `profile`, the theme's
name; `files`, the paths; and `settings`, the keys.

`apply` writes the theme with the finish, layout and window buttons already
chosen. It leaves the fonts as they are and keeps the icon set, in its light or
dark version to suit the theme. `restore` puts back
what the desktop held before the first apply.

## List and keep themes

```sh
bigstyle themes
bigstyle themes --json
bigstyle show-theme >mine.json
bigstyle show-theme Nord --accent '#8a2be2' >mine.json
bigstyle save-theme mine.json
bigstyle save-theme mine.json --replace Mine
bigstyle icon-sets --json
```

`themes` lists the built-in themes, then yours. With `--json` each one holds
its `name`, its `mode`, whether it is `builtin`, its `sibling` in the other
mode, its `scheme` id, its `colors`, the same colors as `worn`: at your
intensity and with your accent, and the sixteen `terminal` colors a terminal
wearing it shows.

`show-theme` prints the document of the theme in use, or of the one named, as
`apply --profile` and `save-theme` read it. `--profile FILE` prints a document
of yours instead of a named theme; `--profile -` reads it from standard input.
`--accent` gives it another accent, moved as far as it must to stay readable on
the theme's colors. Write a name that starts with a hyphen after `--`, as in
`bigstyle show-theme -- -mine`.

`save-theme` keeps a document as a theme of yours, without wearing it, and
prints one JSON object: the `name` it got, numbered when another theme has it,
and its `scheme` id. `--replace` writes it over a theme of yours; the programs
that wear that theme follow it; a name that starts with a hyphen goes with an
equals sign, as in `--replace=-mine`. A document of `-` is read from standard input.

`icon-sets` lists the icon sets `set icons=` takes; with `--json`, each with the
`label` it calls itself.

## Give one program a palette of its own

Some programs, such as BigTerminal, can wear a palette other than the
desktop's. The choice lives in `~/.config/bigstyle/app-schemes.json`, which
those programs watch, so an open window repaints at once.

```sh
bigstyle app-scheme bigterminal dracula
bigstyle app-scheme bigterminal
```

The first line gives `bigterminal` the Dracula palette; the second sends it
back to the desktop's theme. A program id is lowercase letters, digits, `.`,
`_` and `-`.

A scheme id is the theme's name folded to ASCII, lowercase, with words joined
by `-`: Rosé Pine is `rose-pine`. A theme you made takes `user-` before its id.
The palette library lists every id in `schemes.json`: the packaged copy in
`/usr/share/bigstyle/`, and your copy in `~/.local/share/bigstyle/`, which
BigStyle writes with your themes added. Big Claro and Big Escuro are not in
the library.

Programs open the same choice in a window of its own:

```sh
bigstyle-gui --app bigterminal --app-name Terminal
bigstyle-gui --app bigterminal --app-name Terminal --new
```

`--app-name` is the name the window shows, the program id when absent. `--new`
opens the theme editor at once on a copy of what the program wears; the new
theme joins the library and goes on that program.

## Keep a terminal palette as a theme

```sh
bigstyle import-palette "My Terminal" --background '#1e1e2e' --foreground '#cdd6f4' \
  --colors '#45475a,#f38ba8,#a6e3a1,#f9e2af,#89b4fa,#f5c2e7,#94e2d5,#bac2de,#585b70,#f38ba8,#a6e3a1,#f9e2af,#89b4fa,#f5c2e7,#94e2d5,#a6adc8'
```

`import-palette` keeps the sixteen colors as a theme of your own, light or
dark by its background, and prints its scheme id. `--headerbar` sets the color
of the header bar and the sidebar; without it they mix a little of the
foreground into the background.
Importing the same palette again finds the theme made the first time.

## Follow big-compositor's window frame

```sh
bigstyle frame
```

GTK 4 programs draw their own window corners. In big-compositor's session
BigStyle gives them the compositor's: its corner radius and its square corners
under fewer effects, read from `~/.config/big-compositor/config.toml` into
`~/.config/gtk-4.0/bigstyle-frame.css`, and leaves their shadow and sides to
the compositor, which draws them around every window. A menu leaves its shadow
to the compositor too, while the compositor draws one, and any other popover
wears a soft shadow that needs no blur. `frame` writes that file
again and has running GTK 4 programs read it. It also gives Firefox's menus
the shadow rule of the session: in big-compositor's session the compositor
draws a menu's shadow, and in any other Firefox draws its own, from its next
start.

The `bigstyle-frame.service` user unit runs it at each graphical login, and
`bigstyle-frame.path` runs it again whenever the compositor's settings change,
a change made while it runs included, so nobody needs to. With no theme
applied, it writes the frame only in big-compositor's session while the
compositor squares its frames (fewer effects): it then imports
`bigstyle-frame.css` at the end of `~/.config/gtk-4.0/gtk.css`, so GTK 4
windows go square with the compositor's, and keeps that import. Otherwise it
does nothing before the first apply.

## Write the palette library for a package

```sh
bigstyle export-schemes "$pkgdir/usr/share"
```

`export-schemes` writes the built-in palettes under a folder:
`bigstyle/schemes.css`, `bigstyle/schemes.json` and one GtkSourceView style
per palette in `gtksourceview-5/styles/`. The package build runs it so the
library is installed before anybody applies a theme.

## Exit status

| Status | Meaning |
| --- | --- |
| 0 | done |
| 1 | the command failed: a file or desktop setting could not be read or written, or an argument such as a theme file, a scheme id or a program id is invalid |
| 2 | the command line is wrong: an unknown command or option, or a key or value `set` does not take; nothing was written |

## Where it reads and writes

BigStyle follows `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_STATE_HOME`. A
variable that is unset or not an absolute path falls back to `~/.config`,
`~/.local/share` and `~/.local/state`. Firefox profiles are found in
`$XDG_CONFIG_HOME/mozilla/firefox` and `~/.mozilla/firefox`.

`XDG_CURRENT_DESKTOP` names the compositor: a list holding `big-compositor`
means big-compositor, one holding `KDE` means KWin. In BigLinux's session on
KWin (`big:KDE`), an apply also gives KWin the Big title bars when
big-qt-theme's decoration is installed.
