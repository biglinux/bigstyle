#include "window-frame.h"

#include <string.h>

#include "follow-file.h"

typedef struct
{
  /* `[effects] reduced`, or `[decorations] square_corners = "always"`. */
  gboolean square;
  /* `[decorations] corner_radius`, -1 where the file does not set it. */
  int radius;
} WindowFrame;

/* What the file leaves to the theme. */
#define UNSET_FRAME { .square = FALSE, .radius = -1 }

static WindowFrame frame = UNSET_FRAME;
static void (*frame_changed) (void);
/* big-compositor's `config.toml`, and the square outline BigStyle writes
 * beside its stylesheet, once followed. */
static GFile *compositor_config;
/* Present while the compositor reduces effects by default on its GPU. */
static GFile *reduced_by_default;
static GFile *square_outline;

/* Whether XDG_CURRENT_DESKTOP names `desktop`. */
static gboolean
in_desktop (const char *desktop)
{
  const char *current = g_getenv ("XDG_CURRENT_DESKTOP");
  g_auto (GStrv) names = g_strsplit (current != NULL ? current : "", ":", -1);

  return g_strv_contains ((const char *const *) names, desktop);
}

/* A TOML integer in decimal that is not negative, at most `most`, or -1 for
 * any other value or one past TOML's signed 64-bit integers. As `_whole` in
 * compositor.py reads it: no leading zero, `_` only between digits. */
static int
number (const char *value, int most)
{
  const char *start = value[0] == '+' ? value + 1 : value;
  guint64 read = 0;

  if (g_str_equal (value, "-0"))
    return 0;
  if (*start == '\0' || (start[0] == '0' && start[1] != '\0'))
    return -1;
  for (const char *digit = start; *digit != '\0'; digit++)
    {
      if (*digit == '_' && digit != start && g_ascii_isdigit (digit[-1])
          && g_ascii_isdigit (digit[1]))
        continue;
      if (!g_ascii_isdigit (*digit) || read > (G_MAXINT64 - (guint64) (*digit - '0')) / 10)
        return -1;
      read = read * 10 + (guint64) (*digit - '0');
    }
  return (int) MIN (read, (guint64) most);
}

/* A table's header as TOML reads it, without the blanks around its name:
 * `[ decorations ]` is `[decorations]`. Changed in place. */
static const char *
table_name (char *header)
{
  char *end = strrchr (header, ']');

  if (end == NULL)
    return "";
  *end = '\0';
  return g_strstrip (header + 1);
}

/* The keys of the `[effects]` and `[decorations]` tables, read line by line
 * as BigStyle reads them: what does not read leaves the theme's frame. No
 * table name or key holds a `#`, so a comment, or a string after a key, is
 * cut there; the one string read, `square_corners`, holds none, and is a
 * basic or a literal string. */
static WindowFrame
read_frame (GFile *config)
{
  WindowFrame read = UNSET_FRAME;
  gboolean reduced = FALSE, switched = FALSE, always = FALSE;
  g_autofree char *text = read_followed_file (config);
  g_auto (GStrv) lines = NULL;
  const char *table = "";

  if (text == NULL)
    return read;
  lines = g_strsplit (text, "\n", -1);
  for (char **line = lines; *line != NULL; line++)
    {
      char *comment = strchr (*line, '#');
      char *equals;
      char *key;
      char *value;

      if (comment != NULL)
        *comment = '\0';
      g_strstrip (*line);
      if (**line == '[')
        {
          const char *name = table_name (*line);

          table = g_str_equal (name, "effects")       ? "effects"
                  : g_str_equal (name, "decorations") ? "decorations"
                                                      : "";
          continue;
        }
      equals = strchr (*line, '=');
      if (equals == NULL)
        continue;
      *equals = '\0';
      key = g_strstrip (*line);
      value = g_strstrip (equals + 1);
      if (g_str_equal (table, "effects") && g_str_equal (key, "reduced"))
        {
          switched = TRUE;
          reduced = g_str_equal (value, "true");
        }
      else if (g_str_equal (table, "decorations"))
        {
          if (g_str_equal (key, "square_corners"))
            always = g_str_equal (value, "\"always\"") || g_str_equal (value, "'always'");
          else if (g_str_equal (key, "corner_radius"))
            read.radius = number (value, 64);
        }
    }
  /* Unset, fewer effects hold where the compositor marks that they do by
   * default on its GPU. */
  if (!switched)
    reduced = g_file_query_exists (reduced_by_default, NULL);
  /* What the compositor draws by: fewer effects square every frame. */
  read.square = reduced || always;
  return read;
}

static gboolean
same (const WindowFrame *one, const WindowFrame *other)
{
  return memcmp (one, other, sizeof *one) == 0;
}

static void
on_square_outline_changed (void)
{
  if (frame.square)
    frame_changed ();
}

/* The compositor's settings rewrite the file for every key they change. */
static void
on_config_changed (void)
{
  WindowFrame now = read_frame (compositor_config);

  if (!same (&now, &frame))
    {
      frame = now;
      frame_changed ();
    }
}

void
window_frame_watch (void (*changed) (void))
{
  if (!in_desktop ("big-compositor"))
    return;
  compositor_config = g_file_new_build_filename (g_get_user_config_dir (), "big-compositor",
                                                 "config.toml", NULL);
  reduced_by_default = g_file_new_build_filename (g_get_user_runtime_dir (),
                                                  "big-compositor-reduced-by-default", NULL);
  square_outline = g_file_new_build_filename (g_get_user_config_dir (),
                                              "gtk-3.0",
                                              "bigstyle-reduced.css", NULL);
  frame_changed = changed;
  frame = read_frame (compositor_config);
  follow_file (compositor_config, on_config_changed);
  follow_file (reduced_by_default, on_config_changed);
  follow_file (square_outline, on_square_outline_changed);
}

/* A window's own outline, never maximized, fullscreen, tiled or drawn
 * without a compositor: those keep the theme's square edges. */
#define FREE_WINDOW                                                                              \
  ".csd:not(.popup):not(.maximized):not(.fullscreen):not(.tiled):not(.tiled-top)"               \
  ":not(.tiled-right):not(.tiled-bottom):not(.tiled-left):not(.solid-csd)"

/* GTK 3 names a dialog's toplevel after its class. */
static const char *const toplevels[] = { "window", "dialog", "messagedialog", "assistant", NULL };

/* `suffix` after each toplevel. */
static void
add_selectors (GString *css, const char *suffix)
{
  for (const char *const *toplevel = toplevels; *toplevel != NULL; toplevel++)
    g_string_append_printf (css, "%s%s" FREE_WINDOW "%s", toplevel == toplevels ? "" : ",\n",
                            *toplevel, suffix);
}

char *
window_frame_css (void)
{
  GString *css;
  gboolean round = !frame.square && frame.radius >= 0;

  /* Set only in big-compositor's session; any other draws the theme's frame. */
  if (compositor_config == NULL)
    return g_strdup ("");
  css = g_string_new (NULL);

  if (frame.square)
    {
      g_autofree char *outline = read_followed_file (square_outline);

      if (outline != NULL)
        g_string_append (css, outline);
    }
  if (round)
    {
      add_selectors (css, " > decoration");
      g_string_append_printf (css, " {\n  border-radius: %dpx %dpx 0 0;\n}\n", frame.radius,
                              frame.radius);
      add_selectors (css, " > .titlebar");
      g_string_append_printf (css,
                              " {\n  border-top-left-radius: %dpx;\n"
                              "  border-top-right-radius: %dpx;\n}\n",
                              frame.radius, frame.radius);
    }
  /* The compositor draws every window's shadow around its geometry and
   * cuts what a window draws past it: a transparent band keeps
   * the edges GTK resizes from outside the window. */
  add_selectors (css, " > decoration");
  g_string_append (css, ",\n");
  add_selectors (css, ":backdrop > decoration");
  g_string_append (css, " {\n  box-shadow: 0 0 0 20px transparent;\n}\n");
  return g_string_free (css, FALSE);
}
