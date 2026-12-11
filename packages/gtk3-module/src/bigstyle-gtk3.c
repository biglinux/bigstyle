/* GTK 3 module: reload BigStyle's stylesheet whenever it is replaced, so
 * running GTK 3 applications follow an apply. GTK 3 reads the user's gtk.css
 * once at startup and never again; it imports the flat style, whose rules
 * every style also sets, so this one covers all of them. It also asks the
 * compositor to blur behind each window.
 *
 * While high contrast is on it loads BigStyle's high-contrast sheet instead:
 * GTK 3 has no media queries, so the module follows the GSettings key. Under
 * big-compositor it gives the windows the compositor's frame above either
 * (`window-frame.h`).
 *
 * Loaded through GTK3_MODULES, which BigStyle sets in environment.d: on
 * Wayland GTK 3 takes no module list from settings.ini.
 */

#include <gdk/gdkwayland.h>
#include <gtk/gtk.h>

#include "background-effect.h"
#include "follow-file.h"
#include "window-frame.h"

#define WATCHED_KEY "bigstyle-blur-watched"

static gboolean blur_windows;
static gboolean blur_menus;
/* Every window and menu shown, so a change of settings reaches them. */
static GPtrArray *windows;

static GtkCssProvider *provider;
static GFile *live_stylesheet;
static GFile *contrast_stylesheet;
static GtkCssProvider *frame_provider;
/* NULL where the accessibility schema is not installed. */
static GSettings *a11y;
static guint pending_reload;

/* The high-contrast sheet, while the key is on and an apply has written it;
 * a style applied before BigStyle wrote one shows as it is. */
static GFile *
current_stylesheet (void)
{
  if (a11y != NULL && g_settings_get_boolean (a11y, "high-contrast")
      && g_file_query_exists (contrast_stylesheet, NULL))
    return contrast_stylesheet;
  return live_stylesheet;
}

/* NULL or a missing file, which is a restore, loads nothing: the theme
 * shows as it ships. So does a file read_followed_file refuses, which every
 * GTK 3 program would otherwise wait on or read whole at startup. */
static void
load (GtkCssProvider *into, GFile *stylesheet)
{
  g_autofree char *text = stylesheet != NULL ? read_followed_file (stylesheet) : NULL;
  GError *error = NULL;

  if (!gtk_css_provider_load_from_data (into, text != NULL ? text : "", -1, &error))
    {
      g_warning ("bigstyle: %s", error->message);
      g_clear_error (&error);
    }
}

/* `announce` tells programs the theme changed once the stylesheet is in:
 * Chrome reads its colors when the theme is announced changed, and an apply
 * announces it before this reload runs. */
static gboolean
reload (gpointer announce)
{
  pending_reload = 0;
  load (provider, current_stylesheet ());
  if (announce != NULL)
    g_object_notify (G_OBJECT (gtk_settings_get_default ()), "gtk-theme-name");
  return G_SOURCE_REMOVE;
}

/* An apply replaces the file in one rename; several events still arrive for
 * it, and one reload covers them all. */
static void
on_stylesheet_changed (void)
{
  if (pending_reload == 0)
    pending_reload = g_idle_add (reload, GINT_TO_POINTER (TRUE));
}

static void
on_contrast_changed (GSettings *settings, const gchar *key, gpointer data)
{
  if (pending_reload == 0)
    pending_reload = g_idle_add (reload, GINT_TO_POINTER (TRUE));
}

static void
follow_frame (void)
{
  g_autofree char *css = window_frame_css ();
  GError *error = NULL;

  if (!gtk_css_provider_load_from_data (frame_provider, css, -1, &error))
    {
      g_warning ("bigstyle: %s", error->message);
      g_clear_error (&error);
    }
}

static gboolean
is_menu (GtkWidget *window)
{
  return gtk_window_get_window_type (GTK_WINDOW (window)) != GTK_WINDOW_TOPLEVEL;
}

/* The window's GdkWindow also holds the client-side shadow; the title bar
 * and the child are laid out inside it, so together they are the content.
 * A menu's popup holds the menu alone. */
static void
apply_region (GtkWidget *window)
{
  GdkWindow *surface = gtk_widget_get_window (window);
  GdkDisplay *display = gtk_widget_get_display (window);
  GtkWidget *child = gtk_bin_get_child (GTK_BIN (window));
  GtkWidget *titlebar = gtk_window_get_titlebar (GTK_WINDOW (window));
  GdkRectangle area, part;

  if (surface == NULL || child == NULL || !GDK_IS_WAYLAND_WINDOW (surface))
    return;
  /* A blurred menu over a blurred window pays twice, so menus only while
   * they are translucent. */
  if (is_menu (window) ? !blur_menus : !blur_windows)
    {
      blur_clear (G_OBJECT (surface), gdk_wayland_window_get_wl_surface (surface));
      return;
    }
  gtk_widget_get_allocation (child, &area);
  if (titlebar != NULL && gtk_widget_get_visible (titlebar))
    {
      gtk_widget_get_allocation (titlebar, &part);
      gdk_rectangle_union (&area, &part, &area);
    }
  blur_set_region (G_OBJECT (surface),
                   gdk_wayland_display_get_wl_display (display),
                   gdk_wayland_display_get_wl_compositor (display),
                   gdk_wayland_window_get_wl_surface (surface),
                   area.x, area.y, area.width, area.height);
}

static void
on_size_allocate (GtkWidget *window, GdkRectangle *allocation, gpointer data)
{
  apply_region (window);
}

/* The surface exists only once the window is shown, after its allocation,
 * so the first region is set after the first frame. */
static void
on_after_paint (GdkFrameClock *clock, gpointer window)
{
  g_signal_handlers_disconnect_by_func (clock, on_after_paint, window);
  apply_region (GTK_WIDGET (window));
}

/* GTK 3 destroys the surface when it hides a window and makes a new one when
 * it shows it again, keeping the GdkWindow: the effect goes with the old one. */
static void
on_unmap (GtkWidget *window, gpointer data)
{
  GdkWindow *surface = gtk_widget_get_window (window);

  if (surface != NULL && GDK_IS_WAYLAND_WINDOW (surface))
    blur_clear (G_OBJECT (surface), gdk_wayland_window_get_wl_surface (surface));
}

static void
on_blur_settings_changed (void)
{
  blur_windows = blur_configure (&blur_menus);
  for (guint i = 0; i < windows->len; i++)
    apply_region (g_ptr_array_index (windows, i));
}

static void
forget (gpointer data, GObject *window)
{
  g_ptr_array_remove_fast (windows, window);
}

static gboolean
on_widget_mapped (GSignalInvocationHint *hint,
                  guint                  n_values,
                  const GValue          *values,
                  gpointer               data)
{
  GtkWidget *widget = g_value_get_object (&values[0]);
  GdkFrameClock *clock;

  if (!GTK_IS_WINDOW (widget))
    return TRUE;
  /* A menu is a popup window around a GtkMenu; tooltips are popups too. */
  if (is_menu (widget) && !GTK_IS_MENU (gtk_bin_get_child (GTK_BIN (widget))))
    return TRUE;
  if (g_object_get_data (G_OBJECT (widget), WATCHED_KEY) == NULL)
    {
      g_object_set_data (G_OBJECT (widget), WATCHED_KEY, GINT_TO_POINTER (1));
      g_ptr_array_add (windows, widget);
      g_object_weak_ref (G_OBJECT (widget), forget, NULL);
      g_signal_connect_after (widget, "size-allocate", G_CALLBACK (on_size_allocate), NULL);
      g_signal_connect (widget, "unmap", G_CALLBACK (on_unmap), NULL);
    }
  /* Every show brings a new surface. */
  clock = gtk_widget_get_frame_clock (widget);
  if (clock != NULL)
    {
      g_signal_handlers_disconnect_by_func (clock, on_after_paint, widget);
      g_signal_connect_object (clock, "after-paint", G_CALLBACK (on_after_paint), widget, 0);
    }
  return TRUE;
}

G_MODULE_EXPORT void
gtk_module_init (gint *argc, gchar ***argv)
{
  GdkScreen *screen = gdk_screen_get_default ();
  GSettingsSchemaSource *schemas = g_settings_schema_source_get_default ();
  GSettingsSchema *schema = NULL;

  if (screen == NULL || provider != NULL)
    return;
  live_stylesheet = g_file_new_build_filename (g_get_user_config_dir (), "gtk-3.0",
                                               "bigstyle-live.css", NULL);
  contrast_stylesheet = g_file_new_build_filename (g_get_user_config_dir (), "gtk-3.0",
                                                   "bigstyle-contrast.css", NULL);
  /* GSettings aborts on a schema it cannot find, so it is looked up first. */
  if (schemas != NULL)
    schema = g_settings_schema_source_lookup (schemas, "org.gnome.desktop.a11y.interface", TRUE);
  if (schema != NULL && g_settings_schema_has_key (schema, "high-contrast"))
    {
      a11y = g_settings_new ("org.gnome.desktop.a11y.interface");
      g_signal_connect (a11y, "changed::high-contrast", G_CALLBACK (on_contrast_changed), NULL);
    }
  g_clear_pointer (&schema, g_settings_schema_unref);
  provider = gtk_css_provider_new ();
  reload (NULL);
  /* Above the user's gtk.css and the flat style it imports. */
  gtk_style_context_add_provider_for_screen (screen, GTK_STYLE_PROVIDER (provider),
                                             GTK_STYLE_PROVIDER_PRIORITY_USER + 1);
  follow_file (live_stylesheet, on_stylesheet_changed);
  follow_file (contrast_stylesheet, on_stylesheet_changed);
  frame_provider = gtk_css_provider_new ();
  window_frame_watch (follow_frame);
  follow_frame ();
  gtk_style_context_add_provider_for_screen (screen, GTK_STYLE_PROVIDER (frame_provider),
                                             GTK_STYLE_PROVIDER_PRIORITY_USER + 2);
  windows = g_ptr_array_new ();
  blur_windows = blur_configure (&blur_menus);
  blur_watch_settings (on_blur_settings_changed);
  g_signal_add_emission_hook (g_signal_lookup ("map", GTK_TYPE_WIDGET), 0, on_widget_mapped,
                              NULL, NULL);
}
