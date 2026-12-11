# Styling GTK 3 on top of adw-gtk3

BigStyle does not write a GTK 3 theme. It writes `~/.config/gtk-3.0/bigstyle.css`,
the flat style imported by one line in `~/.config/gtk-3.0/gtk.css`, and
`bigstyle-live.css`, the whole style the `bigstyle-gtk3` module loads above it.
Both sit on top of adw-gtk3 and change color. This guide is about that seam:
what the files can reach, what the theme below already does, and who else writes
to the same places.

§1 covers measurement: which theme a test session loads, how to read pixels and
how to find the node that paints them. A measurement that skips one of its steps
describes another theme, display or stylesheet than the one in question.

---

## 1. How to measure GTK 3

### Pin the theme

A nested session does not inherit the desktop's GTK theme. `settings.ini` is not
enough: GTK 3 also reads GSettings and the settings portal, and with a fresh
`XDG_CONFIG_HOME` those answer with defaults. Set `GTK_THEME=adw-gtk3`.

`#2d2d2d`, `#f6f5f4` and `#15539e` are GTK's built-in Adwaita. A window that
shows them is not on adw-gtk3, and what it measures does not hold there.

### Read the pixels

Whether two surfaces match is a question for their pixel values, not for the
eye. Count the most common colors in a region:

```python
from collections import Counter
from PIL import Image

im = Image.open(shot).convert("RGB")
Counter(im.getpixel((x, y)) for y in range(lo, hi) for x in range(left, right)).most_common(3)
```

### Find a node by painting it

GTK 3 cannot tell you which node draws a pixel. Give each candidate selector a
unique impossible color, render, and count:

```css
iconview:selected            { background-color: #ff00ff; }
.view:selected               { background-color: #00ff00; }
treeview.view:selected       { background-color: #ffff00; }
.standard-view *:selected    { background-color: #00ffff; }
flowboxchild:selected        { background-color: #ff8000; }
```

A probe that finds none of its colors while the pixel is painted is a result: the
pixel comes from something other than a CSS rule you can name (§5).

### Run the contract gallery

`packages/core/tests/test_gtk_contract_gallery.py` and `test_gtk_toolbar_gallery.py`
build real widget trees, apply the generated stylesheets and read pixels. They
skip themselves unless `BIGSTYLE_CONTRACT_DISPLAY=1`, and they must run in a
nested KWin session so no window lands on a desktop in use:

```sh
dbus-run-session -- kwin_wayland --virtual --width 1280 --height 720 \
  --exit-with-session="env PYTHONPATH=packages/core/src:packages/gui/src:packages/core/tests \
    GTK_A11Y=test BIGSTYLE_CONTRACT_DISPLAY=1 \
    python -m pytest -q -p no:cacheprovider packages/core/tests/test_gtk_contract_gallery.py \
      packages/core/tests/test_gtk_toolbar_gallery.py"
```

A baseline is only a baseline for the display that produced it: some checks skip
themselves by output scale. Compare before and after on the same session, and when
a run reports no failures, check that it ran.

A string assertion can check that `box-shadow` says what you meant; only a rendered
pixel shows that GTK clipped it to the allocation and drew nothing.

### Measure the sheet you passed, not the one installed

GTK reads the user's own `gtk.css` when it opens a display, so a probe that leaves
`XDG_CONFIG_HOME` alone measures whatever BigStyle last applied.
`packages/core/tests/conftest.py` points it at an empty directory before GTK is
imported; a throwaway script has to do the same.

### Keep a control in every probe

A copied `gtk.css` brings its `@import` lines with it, and GTK 3 abandons the whole
sheet at an import that fails. Every probe then reads zero, which looks exactly
like a selector that does not match. Include one app you know the selector
matches: if the control paints and the subject does not, the finding is real; if
neither paints, the directory is wrong.

### Confirm a fix with the original measurement

Repeat the measurement that showed the defect: the same window, the same action
and the same probe. A diff or a passing test does not show what GTK paints.

---

## 2. Where BigStyle's file sits

`~/.config/gtk-3.0/gtk.css` is loaded at `GTK_STYLE_PROVIDER_PRIORITY_USER`, above
the theme.

**Rule.** A property BigStyle sets wins over the theme's, however specific the
theme's rule: GTK takes each property from the highest-priority provider that sets
it, so `!important` is never needed. What BigStyle cannot reach is a node its
selector does not match, or a property it leaves to the theme. Specificity decides
only between rules of one provider (§9).

**Rule.** Define each `@define-color` name once. A provider keeps one table of
names, and the last definition reaches every rule that reads the name, those
printed before it too. `generate_gtk3_css` emits the palette definitions first,
each name once.

## 3. Named colors cross provider boundaries

A theme rule such as `mix(currentColor, @window_bg_color, 0.85)` resolves
`@window_bg_color` through the whole provider chain, BigStyle's included.
Redefining a name the theme consumes recolors every theme rule that reads it.

**Rule.** Prefer redefining a name the theme already consumes over writing a rule.
One `@define-color` reaches every rule the theme has for that color, including the
ones nobody has found.

## 4. The name contract

adw-gtk3 defines about 90 names. Three groups matter:

**Names it derives everything else from.** Publishing these is how the palette
works: `window_bg_color`, `window_fg_color`, `view_bg_color`, `view_fg_color`,
`headerbar_bg_color`, `headerbar_fg_color`, `headerbar_backdrop_color`,
`sidebar_bg_color`, `sidebar_fg_color`, `card_bg_color`, `card_fg_color`,
`popover_bg_color`, `popover_fg_color`, `dialog_bg_color`, `dialog_fg_color`,
`accent_bg_color`, `accent_fg_color`, `destructive_bg_color`, `success_bg_color`,
`warning_bg_color`, `error_bg_color`.

`error_bg_color` is easy to miss: adw-gtk3 defines it from its own red, so a
palette that publishes only `destructive_bg_color` still shows Adwaita's red on
every error surface.

**Names it derives, which BigStyle leaves alone.** The fifteen classic `theme_*`
aliases, `borders`, `unfocused_borders` and every `*_shade_color`. The theme
derives them from what BigStyle publishes, and derives them better: it mixes
`insensitive_bg_color` between window and view, dims `theme_unfocused_fg_color`,
and bases `theme_unfocused_base_color` on the window.

`accent_color` is the exception: the profile publishes it already resolved to read
4.5:1 as text on the window and the view (`TEXT_ON_PLANE` in `model.py`), which the
theme's fixed mix does not guarantee.

**Names whose value is a foreground on a fill BigStyle publishes.** The theme fixes
`destructive_fg_color`, `error_fg_color`, `success_fg_color` and
`warning_fg_color` at white or 80% black, which fails on a pastel status color.
`palette.py` resolves them against the actual fill.

**Rule.** Before publishing a name, grep the theme for it. If the theme derives it
from something BigStyle publishes, publishing it is a downgrade. If the theme
defines it from its own literal, BigStyle publishes it or the palette leaks.

## 5. A selection has two independent sources, and they disagree

A selected row's background can come from either of two places:

1. **The named color.** A `GtkCellRenderer`, and any widget that calls
   `gtk_render_background` on its own style context, paints from
   `theme_selected_bg_color`, which adw-gtk3 defines as the full `@accent_bg_color`.
2. **The stylesheet.** adw-gtk3's own rules say something else for the same state:

   ```css
   treeview.view:selected, .view:selected, iconview:selected, .view text:selected {
     background-color: alpha(@accent_bg_color, 0.25);
     color: @window_fg_color;
   }
   ```

Each source supplies only its own half, so whichever paints the band, the other's
foreground can land on it: the window foreground on a full light accent reads near
1:1. No single foreground is legible on both backgrounds, so the backgrounds are
unified before a foreground is chosen.

**Rule.** Both halves of the pair, or neither. A rule that sets a selection
background states its foreground in the same rule, and the pair is one the profile
resolved together: `ColorPreset.profile()` runs `resolve_semantic_pair` so
`accent_bg_color` and `accent_fg_color` clear 4.5:1.

**Rule.** Views unify to the full accent, not to the tint: the named-color source
cannot be redefined per widget, so the stylesheet source is the one that moves.
Rows of a list or a sidebar have no cell renderer and take a neutral tint of their
own foreground. Both live in `SELECTION` in `palette.py`.

## 6. A cavity is identified by asymmetry, never by a box

WCAG SC 1.4.11 asks 3:1 of the visual information that identifies a component, not
of a border. A full perimeter at 3:1 reads as a drawn frame. A cavity has three
candidates for that 3:1, and which can carry it depends on the fill:

| fill | black top wall | perimeter ring | lit bottom lip |
|---|---|---|---|
| `#ffffff` (light) | 42% → 3.07:1 | 42% → 3.07:1 | unreachable, 1.00:1 |
| `#1d1d20` (dark) | 100% → 1.25:1 | 34% → 3.07:1 | 34% → 3.07:1 |

**Rule.** A recess spends its 3:1 on the wall the regime can draw: the shaded top
on a light fill, the lit lip on a dark one, and no perimeter. `tokens.edge_is_lit`
is that flag; `inset_relief` and `path_well_floor` in `relief.py` follow it.

**Rule.** A disabled or backdrop field carries neither cue: 1.4.11 exempts a
component that is not available for interaction.

## 7. `background-image` hides `background-color` on the same node

Both properties apply and the image is composited over the color. An opaque
`background-image: image(...)` on a node hides every `background-color` its states
set, `:selected` included.

**Rule.** A flat opaque fill written as `image()` excludes the states that carry
their own background: `treeview.view:not(:selected)` (`UNSELECTED` in
`app_fixes.py`).

**Rule.** Prefer `background-color` for a flat fill, and use `image()` only where a
color is not enough.

## 8. A tree view renders one row at a time through one node

`treeview.view` is a single CSS node, and GTK 3 renders each row through it with
its own render area and state flags:

- **A gradient is repainted per row.** A `linear-gradient` on that node is not one
  sweep down the pane but the same sweep inside every row, a sawtooth.
- **The selected row is this node in its selected state.** That is why §7's
  exclusion is `:not(:selected)` on the same selector.

**Rule.** Never put a gradient on `treeview.view`. A pane's sweep goes on an
ancestor that renders once; if nothing behind the view paints, the view keeps a
flat fill and the pane goes without a sweep (`GTK3_SIDEBAR_VIEWS` in
`app_fixes.py`).

## 9. Specificity beats document order, and `:not()` counts

Within BigStyle's sheet, CSS resolves by specificity first and document order breaks
ties; against the theme, provider priority wins outright (§2).

- A long `:not()` chain raises specificity. `button:not(.flat):not(.osd)` outweighs
  `toolbar button`, so an override written later with an ancestor for scope can
  silently lose.
- Repeating a term that already matches everything (`:not(.osd)` a second time)
  raises specificity without changing what the selector selects.
- A child combinator fails silently when the real tree is deeper.

**Rule.** When an override does not take, count the specificity before changing the
declaration, then verify with a pixel diff. Whether two rules with different
ancestors meet on one node is a fact about the widget tree, not the stylesheet, so
no static check settles it: render it in the gallery.

## 10. Node names are measured, not guessed

The documented CSS trees hold for stock widgets. Applications ship their own, and
several file managers use nodes nothing standard reaches:
`scrolledwindow.nemo-places-sidebar`, `treeview.view.places-treeview`,
`.shortcuts-pane`, `.nautilus-path-button`, `.path-bar`.

Two traps:

- A node can parse, match and never reach a pixel. `AdwTabBar` keeps its opaque
  tray two nodes below `tabbar`, which is why the depth layer targets
  `tabbar > revealer > box.box`.
- A container can be the surface. The wide area of Thunar's path bar is the bare
  `.path-bar` container, not a stretched button.

**Rule.** Use the paint probe from §1 before naming an application node, and keep
application selectors in `app_fixes.py`, each with what the probe showed.

## 11. BigStyle is not the only writer

BigStyle edits only its own keys in shared files and leaves every other line alone
(`keyfile.edit`); its own content lives in files it owns.

- **`gtk.css`** is shared: BigStyle adds and removes one import line
  (`ensure_import`, `remove_import` in `gtk.py`). Everything else is the person's.
- **`settings.ini`** holds `gtk-theme-name`, `gtk-application-prefer-dark-theme`,
  the icon theme and the font keys BigStyle writes; any other writer, such as
  Plasma's GTK settings module where it is installed, may rewrite them from
  `kdeglobals`, so the values BigStyle writes there match what it writes to
  `kdeglobals` and GSettings.
- **GSettings** `org.gnome.desktop.interface` carries the same theme, color scheme,
  icon and font choices, because on Wayland GTK reads it before `settings.ini`.
- **The icon set** follows the theme's lightness: a set that bakes its glyph color
  needs the dark sibling under a dark palette (`resolve_icon_set` in `icons.py`).
  BigStyle writes the sibling to `kdeglobals`, `settings.ini` and GSettings
  together.

**Rule.** Before writing outside a file BigStyle owns, check who else writes it,
and write only keys, never the whole file.

## 12. Before changing a rule

1. Grep adw-gtk3 for the property and the node. What does the theme already do?
2. Is there a named color that reaches this instead of a rule? (§3)
3. If it is a state background: does the rule state both halves of the pair? (§5)
4. If it is an opaque fill: which states did you exclude? (§7)
5. If the override did not take: count specificity. (§9)
6. If it names an application node: where is the probe that found it? (§10)
7. Re-take the original measurement, with `GTK_THEME` pinned. (§1)
