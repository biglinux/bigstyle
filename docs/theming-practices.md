# Theming practices for BigStyle

Notes for whoever edits the GTK generators in `packages/core/src/bigstyle/`
(`gtk.py`, `palette.py`, `relief.py`, `depth.py`) or the Qt style in big-qt-theme.
Each rule names how to check it, so a reader can re-take the measurement instead of
trusting the sentence.

Measured against GTK 4.22, GTK 3.24, libadwaita 1.9, KWin 6.7 and Qt 6.

---

## 1. A GTK named color has one value at a time

Within one stylesheet, the last `@define-color` of a name is the value every rule in
it reads, rules printed before it included: redefining a name halfway down recolors
the whole file, not the rules after it. Across stylesheets, the highest-priority
provider that defines the name wins for every rule that reads it, the theme's too,
which is how BigStyle's palette reaches the theme's rules (§2).

**Rule.** Define each name once per generated sheet.

**How to check.** Grep the generated file: each name has one `@define-color`.

## 2. libadwaita has two color systems, and both are read

libadwaita styles its widgets through CSS variables (`--window-bg-color` on `:root`),
while `@define-color window_bg_color` still recolors the rules that read the named
color. What stays frozen is the GTK 3 era alias set (`@theme_bg_color`,
`@theme_base_color`, `@content_view_bg`, `@wm_*`).

**Rule.** Publish both. `gtk4_as_variables` in `gtk.py` turns the GTK 4 sheet's named
colors into custom properties, and `gtk4_color_variables` republishes the palette
under libadwaita's own variable names. Never rely on a `@theme_*` alias to reach a
libadwaita widget.

Not every variable propagates: `--sidebar-bg-color` reaches every node of a sidebar,
`--headerbar-bg-color` does not reach the bar, which is why the depth layer still
names the chrome nodes (`_elevated_regions` in `elevated.py`).

## 3. GTK 3's parser predates CSS Color 4 and custom properties

`rgb(255 255 255 / 20%)` parses in GTK 4 and aborts the GTK 3 parse: GTK 3 stops at
the error and discards every rule after it. A custom property does the same.

**Rule.** Emit `rgba(r, g, b, a)` everywhere and keep custom properties out of the
GTK 3 sheet. `test_gtk3_colors_use_parser_syntax` in
`packages/core/tests/test_adapters.py` guards it.

Same failure class: a `box-shadow` list containing `none` makes GTK discard the
whole rule. `shadow_value()` drops empty and `none` layers.

## 4. Shadow reach scales with the control

A cast sized for a 34 px button is larger than a 16 px knob, and reads as a smear.

| Tier | Offset / blur | Nodes |
|---|---|---|
| Region | 2 / 4 | header bars, sidebars, toolbars |
| Raised | 1 / 2, plus the relief recipe | buttons, toggles, entries, tabs |
| Knob | 1 / 1 | switch slider, check, radio |
| Floating | 3 / 10 | menus, popovers, dialogs |

The numbers live in `_LADDER` in `depth.py`; `raised_relief(knob=True)` applies
the knob reach.

## 5. Elevation changes its medium with the plane

Window planes sit near L\* 9 to 22 or 90 to 98, and each regime has a dead side: a
black cast barely moves a dark plane, white barely moves a light one. A symmetric
light and shadow pair cannot be balanced on both.

**Rule.** A light plane elevates by casting a shadow; a dark plane elevates by
growing lighter. `relief_for()` in `depth.py` crossfades between the two by the
plane's L\*, and it is the only place that decides how deep anything looks. A
control has a face a few L\* off its plane and an identifying edge at the 3:1
non-text floor (`identifying_edge_alpha`).

**Corollary.** Every relief token is pure `#ffffff` or `#000000`, with the strength
in the alpha beside it. A tone derived from the palette is invisible at one end of
the gamut and harsh at the other, and a token that already carries alpha multiplies
again wherever it is wrapped in `alpha()`.

A card is the theme's card color moved to `CARD_FACE_STEP` above the page: 7 L\*
on a dark plane, 2 on a light one. Nearer white, sRGB has no room for a tint, and
every light theme's cards turn the same white.

**How to check.** Measure in L\* (`perceptual_lightness`), not in relative luminance
or HSL.

## 6. A handful of recipes

**Rule.** Every shadow comes from `raised_relief`, `inset_relief`,
`recess_relief`, `round_relief`, `region_relief`, `floating_relief`,
`focus_collar` or `shadow_value`. A rule written inside a plain string uses the
`__RAISED__` / `__INSET__` / `__REGION_*__` / `__FLOATING__` placeholders that
`resolve_relief()` substitutes. A hand-written recipe for one widget is the defect.

**How to check.** `test_layer_paints_few_backgrounds_and_recipes` in
`test_elevated_layer.py` counts the distinct recipes and fails when they grow.

## 7. A finish adds room only inside bars

A finish moves no margin, padding or size, with one exception: in every finish
but Flat, controls stand off their bar, and raised ones cast below themselves,
so a header bar gains `BAR_ROOM` above and below its own padding and a toolbar
takes `TOOLBAR_ROOM` (`bar_room_css` in `relief.py`, `takes_bar_room` in
`depth.py`). The bar's light reaches its taller height (`REGION_SWEEP_REACH`).
`test_the_layer_moves_no_geometry` holds everything else still.

The Floating and Layers layouts are the other source of geometry: they part
the sidebar from the content with margins of `GAP` (`layout.py`). They are a
layout, chosen apart from the finish.

A program that sizes its own bars from a provider at user priority, added
after `gtk.css`, outranks these rules. The GTK 4 sheet publishes the two
sizes as `--bigstyle-bar-room` and `--bigstyle-toolbar-room` on `:root`, set
in every finish but Flat, for such a program to read with a fallback of 0.

## 8. A finish shapes controls; transparency is the person's

The finish is `Look` in `depth.py`, the Finish setting in the window and
`style=` on the command line. Each look is one `ReliefRecipe` in `_RECIPES`:

| Look | What a control wears |
|---|---|
| Flat | no relief, no shadow |
| Tonal | no relief: a tint of the accent fills a button (`tonal_button`) |
| Soft | a shaded face and a wide, faint cast, without a ring |
| Molded | the face takes its plane's color, lit above left and shaded below right (`mould_weights` in `relief.py`) |
| Glazed | a gloss over the top of the face that ends on a hard line at `gloss_stop` |

Flat and Tonal paint no material (`is_elevated` is false): the Elevated layer
in `elevated.py` writes nothing for them, and Tonal's button tint comes from
`tonal_button`. A new desktop starts at Flat (`DepthPreferences.defaults`).

**Rule.** No finish changes transparency. Each surface's opacity lives in the
profile (`SurfaceOpacity` in `model.py`: header bar, sidebar, content and menus,
0 to 100), set per surface in the window or for all four by
`bigstyle set transparency=`. High contrast is the one exception: it makes every
surface opaque (`high_contrast` in `contrast.py`), since its 7:1 holds on the
plane alone, and the GTK rules that let the desktop through apply only at the
stock contrast. The Qt style and the title bars follow the same rule.

## 9. Legibility moves the coordinates; identity lives in the hue

A preset states one foreground and the palette uses it on several planes, so a
foreground chosen against the window can fail on the sidebar or a tint.

**Rule.** A published color may move along the black and white axis and never
change hue. Text moves as far as it must; a colored fill with a label keeps its hue
and the label flips to black or white when moving the fill is not enough. The move
happens once, in `ColorPreset.profile()`, so the stored role, the editor, KDE and
GTK see the same color. `color_math.legible_text` is the only implementation and
`model.TEXT_ON_PLANE` the only table of which foreground is read on which plane.

**How to check.** `tools/theme_matrix` renders the same fixture in GTK 3, GTK 4,
Qt 5 and Qt 6 for every theme and depth (`render.py`, `sheet.py`), and `measure.py`
reports each role's contrast and its distance from GTK 4.

## 10. Alpha belongs on the surface, not on the shared name

`@window_bg_color` is read by rules for panes that must stay opaque. Alpha on the
name makes each of them compose its own transparency over an already transparent
toplevel, darker wherever two panes overlap.

**Rule.** Keep the shared name opaque and put the alpha on the node that should be
see-through (`window_plane_css` in `palette.py`); the depth derivation reads the
opaque value so contrast arithmetic stays defined.

## 11. One plane a window, the bars no clearer than it

Header bar, sidebar, content and menus each have an opacity of their own.
Painting only adds, so a bar over a plane can never be clearer than the plane,
and GTK's CSS cannot clear a window for what it holds: it has no `:has()`, and
`:not()` takes one simple selector. Only code inside the program could leave
the window clear and let each region paint its own plane.

**Rule.** A GTK 4 window keeps one plane, at the content's opacity, under
everything (`window_plane_css`). A bar lying on it paints only what the plane
lacks (`bar_layer` in `color_math.py`), so it can be as see-through as the
content and no more; the Style page holds the header bar and sidebar sliders
at the content's transparency. The window takes the view color when it is
marked `.view`, as Nautilus is, and a dialog inside it takes the content's
opacity as a menu takes its own. The published `--sidebar-bg-color` keeps its
own alpha: shells paint whole surfaces with it, with no plane behind them, and
a compensated value there turns them clear.

The Floating and Layers layouts part the panes of every libadwaita split view,
wherever it sits (`_gtk4_panels` in `layout.py`): the `navigation-split-view`
or `overlay-split-view` node paints the layout's plane over the window's, again
only what that plane lacks, and its panes become cards. BigFiles names its own
nodes. In Layers the plane is the view color at the content's opacity, which no
layer over an equally translucent window plane can reach, so there the
translucent content shows the window's color.

Menus and popovers take their own opacity (`menus_css`, big-qt-theme's
`MenuOpacity`) and stay opaque while it is 100, whatever the other surfaces
are.

**How to check.** Over a black backdrop, a region's pixel divided by its
color is its opacity.

## 12. The compositor blurs what a window lets through

`kwinrulesrc` has no blur property, and a program asks for blur on its own
surfaces. big-compositor needs no request: it blurs every translucent window,
popup and X11 window that asks for nothing through the window's own alpha,
leaving out what the window reports opaque (`wl_surface.set_opaque_region`)
and buffers without alpha. A request through `ext-background-effect` or KDE's
blur wins, and an empty one blurs nothing. BigStyle's GTK 4 windows ask for
nothing: GTK asks through `ext-background-effect` only for a `backdrop-filter`
of 20px or more (`gsk_render_node_compute_background_blur`), which BigStyle's
sheets do not use, so the compositor blurs their translucent plane. KWin blurs
only what asks, so there a translucent GTK 4 window shows the desktop unblurred.

GTK 3 has no such request of its own, so its module (`packages/gtk3-module`,
through `background-effect.c`) asks the compositor to blur the content of each
toplevel, without the client-side shadow, and the menus while they are
translucent; what shows through is decided by the alpha the stylesheet paints.
It asks for the windows only while their content is translucent: the bars are
never clearer than the content (section 11), so an opaque content leaves
nothing to see through. A theme with opaque windows and translucent menus
writes `Windows=false` in `blur.ini`, and only the menus are blurred.

A stylesheet that gives a window or a popover's contents a `backdrop-filter` of
20px or more, such as Big GNOME Center's window material, has GTK ask for that
region itself: a rounded clip to the widget's border box around the blurred
paste of its backdrop (`gtk_widget_create_render_node`).

A `backdrop-filter` costs the program twice. While GTK holds the compositor's
effect it walks each frame's render nodes for the blur region, though it sends
the region only when it changes. And it blurs on the GPU at every frame what
the copy under the widget holds: for a pane above the window's own content,
that content, which is the effect a frosted bar asks for; for the window
itself, nothing. GTK pastes that nothing inside a repeat node wider than the
window by the blur's reach (`gtk_widget_create_render_node`), whose bounds stay
whole, so the renderer still draws a transparent image the size of the window
and blurs it (`gsk_gpu_node_processor_add_blur_node`). Only opaque content in
front of it spares that work, and a translucent material leaves none.

Measured with GTK 4.24.1 on a 900x600 window scrolling a list at 60 fps: an
i5-13400 with a GTX 1660 Ti (GSK's GL renderer), an i3-2375M with its HD 3000
(GL), and a Ryzen 7 5700U with its Radeon (Vulkan), CPU and GPU time a frame of
the program itself. On big-compositor, with an opaque list over the window's
translucent plane:

| | i5-13400, CPU | i3-2375M, CPU | i3-2375M, GPU | R7 5700U, CPU | R7 5700U, GPU |
| --- | --- | --- | --- | --- | --- |
| a translucent plane, no filter | 1.0 to 1.5 ms | 3.0 ms | asleep 60%, 0.25 W | 1.4 ms | 0.29 ms |
| the filter on the window | 4.3 ms | 11.0 ms | asleep 87%, 0.23 W | 3.4 ms | 0.30 ms |
| the same, GTK without the compositor's effect | 2.3 to 2.5 ms | 3.1 ms | asleep 60%, 0.25 W | 1.0 to 1.5 ms | 0.26 to 0.32 ms |
| the filter on a bar above the scrolling list | 3.5 ms | 3.8 ms, at 49 fps | never asleep, 7.6 W | 2.1 to 2.5 ms | 1.8 ms |

On GNOME Shell 51.1, with Big GNOME Center's window material, whose
transparent views leave the libadwaita list translucent over the plane, the
GPU blur of the window's empty copy comes back; the R7 5700U paid the same on
big-compositor with that content, 4.3 to 4.6 ms of GPU a frame:

| | i5-13400, CPU | i3-2375M | R7 5700U, CPU | R7 5700U, GPU |
| --- | --- | --- | --- | --- |
| the material without its filter, no blur | 0.9 to 1.3 ms | 60 fps, 2.8 to 3.4 ms, GPU 0.7 to 0.9 W | 1.1 to 1.3 ms | 0.33 to 0.45 ms |
| the material | 4.2 to 6.6 ms | 13 fps, 11.2 to 12.0 ms, GPU never asleep, 7.1 to 7.7 W | 3.9 to 4.0 ms | 4.3 to 4.4 ms |
| the material, GTK without the compositor's effect | 2.3 to 3.0 ms | 16 fps, 3.7 ms, GPU 8.4 W | 1.6 to 1.7 ms | 4.0 to 4.3 ms |

The GTK 3 module watches `blur.ini` and the effect's capability, and the Qt
style rereads `big-qt-themerc` on BigStyle's signal, so a window already open
gains or loses its blur at once. Qt asks through KWindowSystem, which since 6.x
speaks `ext_background_effect_v1` too and sets its region again when the
capability returns.

**Rule.** A translucent program asks for blur over what it lets through, and the
compositor decides whether to draw it. `~/.config/bigstyle/blur.ini` is the
theme's part: present while any part is translucent, it carries the corner
radius, whether menus are translucent and whether the content is opaque;
without it the GTK 3 module asks for nothing. big-qt-theme's
`BlurTransparentTitleBars` stays on, since the Qt style asks only where it
paints translucent. Whether blur is drawn is the compositor's switch, which it
announces as the capability: big-compositor's `[effects] blur`, held off by
`[effects] reduced`, or KWin's blur effect. BigStyle's
Blur row and `bigstyle set blur=` change that switch where the compositor keeps
it, the only stored value, and the row follows a change made in the
compositor's own settings. While `[effects] blur` is unset, big-compositor
decides by its renderer (on with a graphics card, off drawn in software) and
says only the result, so the row and `bigstyle current` show the capability,
and the key is written when the person switches it. Its strength is the
compositor's alone.

## 13. Corners come from the themes' own rules

libadwaita and adw-gtk3 write every radius as a literal derived from one button
radius of 9px, so no variable carries the person's choice. `corners_css` copies
every rule that sets a radius from the stylesheet in use, rescaled from 9 to
the chosen radius, pills and circles kept. All of them, zeros included: a user
stylesheet outranks the theme whatever the specificity, so copying only the
rounded rules would round a flat entry and the inner edges of linked buttons.
At 9px nothing is written. A window is rounder than its controls by the same
ratio (`window_radius`), and the KWin decoration's corners, the blur region and the
frame big-compositor draws (`[decorations] corner_radius` in its
`config.toml`, edited only when the file exists) all take that value.

## 14. big-compositor's frame reaches the windows that draw their own

big-compositor draws every window's and menu's shadow, and the `border_width`
wide sides, around the window's geometry, and cuts what a program draws past
it, X11 programs included through `_GTK_FRAME_EXTENTS`. The shadow is
libadwaita's, scaled by the `[decorations]` keys of its `config.toml` that the
Style page writes: `shadow_size`, `shadow_strength` and their `_inactive`
pairs for windows, `menu_shadow_size` and `menu_shadow_strength` for menus,
and `shadow_color`, unset for the scheme's shade in `roles.json`
(`elevation.<scheme>.shade`). A size of 0 takes that shadow away, and Reduce
visual effects every shadow.

GTK windows draw their own corners, so they wear the compositor's, only where
`XDG_CURRENT_DESKTOP` names big-compositor. With every frame square
(`square_corners = "always"`, or Reduce visual effects, `[effects] reduced`)
they wear `bigstyle-reduced.css` (`generate_reduced_css`): windows, their title
bars and dialogs go square, while menus, popovers, tooltips, cards and controls
keep their corners, and so does `--bigstyle-corner-radius`, the control radius
programs read. Otherwise a window takes `corner_radius`. In place of their own
shadow they draw only a transparent band, the edges GTK resizes from, since
the compositor would cut it anyway. A GTK 4 menu draws no shadow while the
compositor draws menus' (`menu_shadow_size` and `menu_shadow_strength` above 0,
effects not reduced): it would show twice along the side of its arrow, which the
compositor's cut leaves. Other popovers, and menus when it draws none, wear
libadwaita's shadow as unblurred layers, since each blur costs GTK a shader over
the whole popover. Under high contrast they keep libadwaita's. Maximized, tiled and fullscreen windows
keep the theme's square edges.

GTK 4 windows read it from `bigstyle-frame.css` (`window_frame_css` in
`gtk.py`), which `gtk.css` imports after the theme so it outranks the theme's
corners. An apply writes it, and `bigstyle frame` writes it again when the
compositor's settings change: the `bigstyle-frame.path` user unit runs it on
every write of `config.toml`, and running programs read it as they read a new
theme. GTK 3 reads `gtk.css` once, so its module reads the keys itself and
follows every change (`window-frame.c`), loading the frame above every other
stylesheet.

**Rule.** A rule that rounds anything with the window's radius, in the themes or
in BigStyle's own sheets (an integrated window button's outer corner), gets its
square counterpart in `generate_reduced_css`.

**How to check.** `test_window_frame.py` renders GTK 4 windows as the keys
change, and the GTK 3 module suite renders its own; for a new rule, crop the
corner in a nested KWin session with `square_corners = "always"`.

## 15. Check the value in the file the plugin actually opens

big-qt-theme's `breeze.kcfg` declares `<kcfgfile name="big-qt-themerc"/>`, so the
file is `~/.config/big-qt-themerc`.

**Rule.** After changing anything that reaches Qt, read the key back out of
`~/.config/big-qt-themerc`. Config keys are `QStringLiteral`, so they are UTF-16
in the binary: `strings -el`, not plain `strings`.

## 16. The Qt half paints the GTK recipe

BigStyle resolves the relief once, in `depth.py`, and writes the result into
`big-qt-themerc` as the `Depth*` keys: the edge, band, face and cast weights, in pure
white and black, for the palette being applied. The Qt style draws those numbers; it
derives nothing from its own palette.

**Rule.** A change to the GTK recipe that Qt should follow changes
`qt_theme.py`'s `_depth` and the painter in `breezehelper.cpp` together. A QStyle
cannot paint outside its widget, so the cast has to fit the margin the button
reserves (`DepthShadow*Inset`).

KDE color schemes have no sidebar role, so a Places panel would sit on the
window plane while GTK gives its sidebars their own. `SidebarBackground` carries
that plane, and the Qt style paints it behind a side panel's transparent viewport. KIO
draws the Places section headings as 60% of the window text over the window
color, so in light palettes they stay near 3:1 whatever the plane.

Transparency reaches Qt through `WindowOpacity` and the alpha of
`SidebarBackground`. The Qt style gives a main window or dialog an alpha channel when
it is polished, before its surface exists, so a window already open keeps its
opaque surface until reopened. Over a translucent window the sidebar fill
replaces the plane rather than adding to it, so Qt needs no `bar_layer`. A view
of files or items is content, as GTK's is: while windows are translucent its
viewport is left clear and the Qt style fills it with `Base` at the window's opacity
(`isTranslucentContentView`), scroll bar strip included. KTextEditor paints its
page from its color theme over nothing of the window, and fills each line's
background twice, the space past the last line once. An apply writes a
`BigStyle` theme whose page takes the alpha that, laid twice, shows the
content's opacity where the text is (past the last line more shows through),
and points Kate and KWrite at it, unless somebody chose another theme.
Such a window is painted with `CompositionMode_Source`, so anything laid over
a fill afterwards, such as the tools area's sweep, switches back to
`SourceOver` or replaces the fill with its own faint alpha.

## 17. KWin rereads its title bar palette only on KConfigWatcher's signal

KWin keeps the decoration palette until `org.kde.kconfig.notify.ConfigChanged`
arrives on `/kdeglobals`; `KGlobalSettings` notifications do not reach it, and a
title bar keeps the previous colors until KWin restarts.

**Rule.** Every write to `kdeglobals` ends with that signal (`notify_desktop`).

## 18. Qt caches its configuration in POD statics on purpose

`StyleConfigData::self()` is freed by `__cxa_finalize` while Qt is still delivering
events, so reading it during teardown crashes the application.
`QCoreApplication::closingDown()` does not guard it.

**Rule.** Every configuration value the painter needs is read once in
`refreshConfigurationCache()` into a POD static in `breezemetrics.h`. Painters read
the cache, never the config object.

## 19. `BoxShadowRenderer` is for window shadows

At control sizes its box filter overruns rows and corrupts the heap
(`free(): invalid next size`). Bounding the blur to the box size does not fix it.
Control relief is painted as stacked rounded rectangles with `QPainter`
(`paintCast` and `paintInsetShadow` in `breezehelper.cpp`).

---

## Verifying a change

In order of cost. Stop at the cheapest one that can answer the question.

1. **Grep the generated file.** Whether a rule exists, which node it targets, what
   order the definitions are in, whether a token is still referenced: all of this
   is text, and the text is better evidence than a picture.
2. **Generate and diff.** `generate_gtk3_css` and `generate_gtk4_css` are pure
   functions. Compare two finishes directly rather than rendering both.
3. **Render and sample pixels.** Only for questions the code cannot answer: what
   color something actually is, whether two surfaces differ, whether a shadow
   overruns its control. Take the numbers, not the impression.
4. **Look at one image.** Last, cropped to the region in question.

Never audit a finish by diffing a rendered Flat baseline against a rendered Soft
one: painting a surface the color it already had is indistinguishable from not
painting it.

### Rendering safely

Use a nested KWin session with a session bus of its own, never the desktop
someone is working on. KWin draws into memory and exits with the command's status.
The GTK contract gallery runs there:

```sh
dbus-run-session -- kwin_wayland --virtual --width 1280 --height 720 \
  --exit-with-session="env PYTHONPATH=packages/core/src:packages/gui/src:packages/core/tests \
    GTK_A11Y=test BIGSTYLE_CONTRACT_DISPLAY=1 \
    python -m pytest -q -p no:cacheprovider packages/core/tests/test_gtk_contract_gallery.py \
      packages/core/tests/test_gtk_toolbar_gallery.py"
```

Traps:

- GTK 4 parses the user `gtk.css` at startup and again only when the color
  scheme, contrast or reduced motion it reports to its media queries changes
  (from 4.20; reduced motion from the portal only from 4.24). An apply flips
  high contrast for the few milliseconds the portal takes to pass it on, which
  reaches GTK 4 where the portal's GTK backend serves Settings; the KDE backend
  takes contrast from elsewhere, so there GTK 4 apps follow when the scheme
  turns light or dark, or when reopened. BigStyle's own window flips its own
  reduced-motion setting instead. libadwaita takes light or dark from the
  settings portal; a session without one needs `ADW_DEBUG_COLOR_SCHEME`.
- The GTK 4 sheet holds both palettes under `@media (prefers-color-scheme)`.
  GTK binds the user `gtk.css` provider to the display's settings, so a
  program that forces a scheme, and a scheme switched outside BigStyle, take
  the right palette live. A provider loaded by hand evaluates the queries
  against its own `prefers-color-scheme`, light by default, until bound.
- GTK parses a `@media` block whether it applies or not, at about two thirds
  the cost of one that does: a whole second sheet for high contrast would cost
  every GTK 4 program 1.5 ms at startup. The high-contrast block holds only the
  properties and rules that differ, and the relief's rules sit under
  `prefers-contrast: no-preference`, so libadwaita's high-contrast edges show.
- GTK 3 keeps the `gtk.css` it read at startup, so a rule it held stays in force
  after a style that lacks it. `gtk.css` imports the flat style, which every
  style overrides rule for rule, and the module lays the whole style over it.
- libadwaita keeps its stock values for its named colors (`@accent_bg_color`)
  whatever the custom properties say, and `@define-color x var(--x)` does not
  resolve. The GTK 4 file states every libadwaita name with a literal value.
- GTK draws an SVG's `ColorScheme-Highlight` class in the color the file
  embeds; only KDE swaps in the accent. Both toolkits are given an overlay icon
  set whose name carries the accent, so a change of accent is a change of icon
  theme; KDE too, because kde-gtk-config copies KDE's icon theme over GTK's.
- KWin reads its own configuration, decoration plugin and `kdeglobals` from the
  environment it was started with. To test the title bar, start the session with
  the isolated `HOME` and `QT_PLUGIN_PATH` already set, or KWin keeps the host's.
- `Adw.Application` with a fixed `application_id` is single-instance: launching the
  demo twice gives one window with the first stylesheet. Use `application_id=None`
  when comparing two stylesheets side by side.
- Overlapping windows confound a color reading. Measure a translucent surface
  against a deliberately colored backdrop window and check the arithmetic: 70% of
  `#fafafb` over `#0000ff` is `rgb(175,175,252)`, and that is what the screenshot
  must show.
