# What BigStyle changes on your desktop

Each change in the window, each `bigstyle set` and each `bigstyle apply`
writes the files and settings below. The first one records what each of them
held, and `bigstyle restore` puts that back. Paths are shown at their defaults;
BigStyle follows `XDG_CONFIG_HOME`, `XDG_DATA_HOME` and `XDG_STATE_HOME`.

## Files and settings

| Program | What BigStyle writes |
| --- | --- |
| GTK 3 | In `~/.config/gtk-3.0/`, `bigstyle.css` is the flat style, imported from `gtk.css`. `bigstyle-live.css` is the whole style, which the `bigstyle-gtk3` module loads on top of adw-gtk3. While high contrast is on, the module loads `bigstyle-contrast.css` in its place. `bigstyle-reduced.css` is a square window outline. The module loads it above either style while big-compositor reduces its effects. BigStyle also sets keys in `settings.ini`. |
| GTK 4 | In `~/.config/gtk-4.0/`, `bigstyle.css` is imported from `gtk.css`. It holds a palette for each color scheme. The palette of the scheme not in use is at the intensity chosen for that scheme. Each palette also states what high contrast changes. `bigstyle-frame.css` is imported after it and holds the window corners in big-compositor's session. There the compositor draws the windows' shadow and sides. `bigstyle frame` writes this file. `bigstyle-reduced.css` holds the square outline that frame takes while big-compositor reduces its effects. `settings.ini` sets a text caret twice GTK's width. GTK 4 takes that width only from there. |
| GTK 3 and Qt at login | `~/.config/environment.d/60-bigstyle.conf`, which adds the `bigstyle-gtk3` module to `GTK3_MODULES` and, while big-qt-theme's platform theme is installed, sets `QT_QPA_PLATFORMTHEME=big` unless a value is already set; on Plasma's own desktop that theme steps aside for KDE's |
| Qt 5 and Qt 6 | `kdeglobals` and the `BigStyle` color scheme in `~/.local/share/color-schemes/`, with `Big` as the widget style; `BigStyleHighContrast` for high contrast |
| KWin | `big-qt-themerc` for the Qt style and the Big decoration: colors, relief and title bar translucency; in BigLinux's session on KWin (`XDG_CURRENT_DESKTOP=big:KDE`), `kwinrc` names the Big decoration, which elsewhere stays the one chosen |
| big-compositor | in `~/.config/big-compositor/config.toml`, when the file exists, the `[decorations]` keys for the corner radius, the outline color and the window buttons (`corner_radius`, `outline_color`, `button_*`); the Style page's outline and shadow rows write that table's outline and shadow keys, which restore leaves (below) |
| Kate and KWrite | the `BigStyle` syntax-highlighting theme in `~/.local/share/org.kde.syntax-highlighting/themes/bigstyle.theme`, named in `katerc` and `kwriterc` unless another theme was chosen there |
| GNOME Text Editor | the GSettings key `org.gnome.TextEditor style-scheme`, set to the theme's own style unless another scheme was chosen |
| Firefox | in each profile, one marked block in `chrome/userChrome.css` that gives the title bar buttons the window buttons' shape, size and finish and, in big-compositor's session, leaves the menus' shadow to the compositor, and the `user.js` line that lets Firefox read it; Firefox reads both when it starts |
| Everything | the GSettings keys `color-scheme`, `gtk-theme` and `icon-theme` in `org.gnome.desktop.interface`, and when fonts change, `font-name`, `monospace-font-name`, `font-antialiasing`, `font-hinting` and `font-rgba-order`; one block in `~/.config/fontconfig/fonts.conf` |
| Icons | a copy of the icon set's folder and device icons in the accent color, in `~/.local/share/icons/<set>-accent-<rrggbb>` |
| Flatpak | `~/.local/share/flatpak/overrides/global` gives every Flatpak app read-only access to the GTK folders, `kdeglobals`, the color schemes, `big-qt-themerc` and fontconfig. Until restore, these grants take the place of your own grants of those paths. A path you refused there stays refused, and BigStyle does not grant it. `flatpak override --user --nofilesystem` writes such a refusal as `!xdg-config/gtk-4.0`. While Qt apps follow the colors, the same file sets `QT_QPA_PLATFORMTHEME=kde` and `PLASMA_INTEGRATION_USE_PORTAL=1`. A value you set for either name yourself stays. While that access is turned off, BigStyle keeps `~/.config/bigstyle/flatpak-declined`. |
| BigStyle | `~/.config/bigstyle/depth.json` (finish, layout, window buttons and the intensity of each scheme); `~/.config/bigstyle/blur.ini` while any part is translucent; in `~/.local/state/bigstyle/`, the theme in use (`profile.json`), what restore puts back (`baseline.json`) and, while an apply or a restore runs, an empty `unfinished` |
| Palette library | `~/.local/share/bigstyle/schemes.css` and `schemes.json`, and one GtkSourceView style per palette in `~/.local/share/gtksourceview-5/styles/bigstyle-*.xml`, for programs that give one window a palette of its own |

GTK does not paint an icon set's accent parts in the accent as KDE does, so
both toolkits are given the accent copy. Its name carries the accent, so a
new accent reaches open programs as a new icon set.

## How open programs follow

Running programs are told to reload. Qt apps, GTK 3 apps (through the
`bigstyle-gtk3` module, which `60-bigstyle.conf` loads from the next login) and
the KWin title bars follow at once.

GTK 4 apps parse their stylesheet again when the settings portal reports a new
contrast, so BigStyle turns high contrast on for the moment the portal takes
to pass that on. Where the portal takes contrast from KDE instead, GTK 4 apps
follow a change between light and dark, and anything else when reopened.

Transparency reaches Qt windows opened after the change. Firefox follows when
it starts again.

GTK windows follow big-compositor's Reduce visual effects as it is switched,
only in its session (`XDG_CURRENT_DESKTOP` naming `big-compositor`): there GTK
windows and dialogs go square, as the frames it draws do, while menus,
popovers, cards and controls keep their corners. GTK 3 follows through its
module, GTK 4 through `bigstyle-frame.css`, which `bigstyle frame` writes again
at each change. Under KWin the key is not the compositor's, and title bars stay
round.

## What `bigstyle restore` puts back

Restore puts back every file and setting in the table as it was before the
first apply. It removes the files BigStyle created; the folders it created for
them stay, empty. It takes its block or line out of shared files and leaves
every other line in them. In the Flatpak overrides, it takes out BigStyle's
grants and environment and puts back the grants of those paths you had before
the first apply, such as `xdg-config/gtk-3.0:rw`, where they stood, and your
values for those environment names. A grant you make after it in another form
than BigStyle's `:ro`, with Flatseal or `flatpak override`, gives way to
BigStyle's at the next apply and comes back too. It also removes your copy of
the palette library and the accent copies of the icon sets, with no theme
applied too.

Restore leaves these as they are:

- `~/.config/bigstyle/app-schemes.json`: the palettes given to single programs,
  with `bigstyle app-scheme` or the window a program opens for it.
- Your own themes, in `~/.local/share/bigstyle/profiles.json`.
- With no theme applied, `~/.config/gtk-4.0/bigstyle-frame.css` and its import
  at the end of `gtk.css`, which `bigstyle frame` writes in big-compositor's
  session while it squares its frames (fewer effects), so GTK 4 windows go
  square with them. Restore after an apply takes them out, and the next change
  to the compositor's settings writes them again.
- The compositor's own settings, which the window and `bigstyle set` change
  in place as the compositor's settings do: the blur switch (big-compositor's
  `[effects] blur`, or `blurEnabled` in `kwinrc`), and big-compositor's
  outline and shadow keys in `[decorations]`, which the Style page writes:
  `outline_width`, `outline_width_inactive`, `outline_glow`,
  `outline_glow_size`, `outline_glow_opacity`, `shadow_size`,
  `shadow_size_inactive`, `shadow_strength`, `shadow_strength_inactive`,
  `shadow_color`, `menu_shadow_size` and `menu_shadow_strength`.
  [The bigstyle command](command-line.md) lists the `set` keys for them.
- BigStyle's lock files in `~/.local/state/bigstyle/`, `lock` and
  `contrast-lock`, which keep two BigStyle runs from writing at once.

## How a change stays safe

Shared files such as `gtk.css`, `fonts.conf`, `kdeglobals` and `settings.ini`
get one delimited block or the keys BigStyle sets, never a rewrite. A key
locked with KConfig's `[$i]` flag, on the key, on its group (`[General][$i]`)
or on the whole file, stays as it is: an apply that would change it stops with
an error before changing any configuration file, and restore leaves it, names
it in a warning and puts back the rest. Two things are set aside by an apply
and put back by restore: what BigLinux's earlier theme tool wrote at the top
of `gtk.css`, whose rules override the apps' own surfaces, and your own
Flatpak grants of the paths BigStyle grants read-only.

A configuration file kept as a symbolic link, as stow and chezmoi keep them,
is edited where the link points, and the link stays; restore puts that file
back. A link that points to nothing stops the apply or the restore, which puts
back what it had changed. A link into a read-only tree, such as the Nix store
that home-manager links into, cannot be edited: the apply reports the system's
error and puts back what it had changed. A restore that fails partway can
leave a file that was a link as a regular copy of what it pointed to; the next
restore removes it.

Files are replaced atomically. What restore puts back is saved before an apply
changes the first file, and removed only after a restore has put back the last
one. An apply or a restore that a crash or a power cut interrupts is therefore
a change like any other: the next apply, from the window or the command line,
writes over it, and the next restore takes everything out. What you changed
since is treated as after a finished apply. Restore keeps every key and line
BigStyle does not set, and gives the keys, grants and settings BigStyle set the
values from before it, even where you have changed or revoked them since. A
shared file you removed comes back only to hold such values, or the theme rules
or grants an apply had set aside.
An apply that an earlier version of BigStyle left interrupted is undone whole
first: its files go back to what they held before it.
