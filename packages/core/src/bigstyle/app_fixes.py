"""Application nodes that the stock widget selectors do not reach.

Each entry is a surface an application builds from non-stock widgets, found by
painting candidate nodes one color at a time and reading back which pixels
changed (`docs/gtk3-theming-guide.md` §10). Without a rule here these surfaces
keep the stock palette. Rules change color only: no mode moves geometry.
"""

# Nemo and Thunar wrap the status label in a frame whose border draws a short
# rule across the footer.
STATUS_FRAME = """
statusbar frame,
statusbar frame > border {
  border-color: transparent;
}
"""

# Nothing behind these tree views paints, so the sidebar color has to come
# from the view itself, flat: GTK 3 renders a tree view one row at a time, and a
# gradient would repeat in every row. The selected row is the same node in its
# selected state, so the fill excludes it or the selection disappears.
NEMO_PLACES_SIDEBAR = """\
scrolledwindow.nemo-places-sidebar,
scrolledwindow.nemo-places-sidebar > viewport {
  background-color: @sidebar_bg_color;
}

scrolledwindow.nemo-places-sidebar:backdrop,
scrolledwindow.nemo-places-sidebar > viewport:backdrop {
  background-color: @sidebar_backdrop_color;
}

treeview.view.places-treeview:not(:selected) {
  background-image: image(@sidebar_bg_color);
}

treeview.view.places-treeview:backdrop:not(:selected) {
  background-image: image(@sidebar_backdrop_color);
}
"""

THUNAR_SHORTCUTS_PANE = """\
.shortcuts-pane {
  background-color: @sidebar_bg_color;
}

.shortcuts-pane:backdrop {
  background-color: @sidebar_backdrop_color;
}

.shortcuts-pane treeview.view:not(:selected) {
  background-color: @sidebar_bg_color;
  background-image: image(@sidebar_bg_color);
}

.shortcuts-pane treeview.view:backdrop:not(:selected) {
  background-color: @sidebar_backdrop_color;
  background-image: image(@sidebar_backdrop_color);
}
"""

# The GTK 3 sidebar panes that take the plane and its sweep.
GTK3_SIDEBAR_PANES: tuple[str, ...] = (
    ".sidebar",
    "sidebar",
    "scrolledwindow.nemo-places-sidebar",
    "scrolledwindow.nemo-places-sidebar > viewport",
    ".shortcuts-pane",
    "placessidebar",
)

# The tree views inside those panes stay flat; see NEMO_PLACES_SIDEBAR.
GTK3_SIDEBAR_VIEWS: tuple[str, ...] = (
    "treeview.view.places-treeview",
    ".shortcuts-pane treeview.view",
)

# Every opaque fill on those views excludes the selected row.
UNSELECTED = ":not(:selected)"

# The current page or place. GTK 4 marks a current tab `:selected`, GTK 3
# `:checked`.
GTK4_CHOSEN_ROWS: tuple[str, ...] = (
    "tab:selected",
    ".navigation-sidebar > row:selected",
    "row.activatable:selected",
)
GTK3_CHOSEN_ROWS: tuple[str, ...] = (
    "tab:checked",
    ".sidebar-item:selected",
    *(f"{node}:selected" for node in GTK3_SIDEBAR_VIEWS),
)

# Nautilus's path bar: a button spanning the whole well, which must not be
# drawn as a raised control.
NAUTILUS_PATH_BUTTON = ".nautilus-path-button"
GTK4_ADDRESS_FIELDS: tuple[str, ...] = (".nautilus-pathbar",)

# The class a path bar's container carries: Thunar's, where the area between
# the crumbs is the container itself, and a GTK 4 breadcrumb trail's.
PATH_BAR = ".path-bar"

# big-item-view's column titles (big-gtk-kit), drawn as GTK draws a column
# view's.
ITEM_VIEW_HEADER = "itemheader"

# adw-gtk3 rules the boundary between a menubar and the toolbar below it.
# BigStyle paints both from one plane, where that line would cross a single
# surface.
MENUBAR_JOIN = """
menubar,
.menubar {
  border-bottom-color: transparent;
}
"""
