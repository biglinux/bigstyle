#define _POSIX_C_SOURCE 200809L

#include "follow-file.h"

#include <errno.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>

/* The files followed are settings of a few hundred bytes and BigStyle's
 * GTK 3 stylesheets, which stay under 64 KiB; a file past this bound is not
 * read, so no process holds a stray file in memory. */
#define MAX_FOLLOWED_BYTES (1024 * 1024)

typedef struct
{
  GFile *file;
  void (*changed) (void);
} Followed;

static void
on_folder_changed (GFileMonitor     *monitor,
                   GFile            *child,
                   GFile            *other,
                   GFileMonitorEvent event,
                   gpointer          data)
{
  Followed *followed = data;

  /* The folder itself went: a file monitor would not say so and GLib would
   * look for the folder every few seconds, so it is followed no more. */
  if (event == G_FILE_MONITOR_EVENT_DELETED && g_file_has_parent (followed->file, child))
    {
      g_file_monitor_cancel (monitor);
      g_object_unref (monitor);
      return;
    }
  if (!g_file_equal (child, followed->file) && (other == NULL || !g_file_equal (other, followed->file)))
    return;
  switch (event)
    {
    case G_FILE_MONITOR_EVENT_CHANGES_DONE_HINT:
    case G_FILE_MONITOR_EVENT_CREATED:
    case G_FILE_MONITOR_EVENT_DELETED:
    case G_FILE_MONITOR_EVENT_MOVED_IN:
    case G_FILE_MONITOR_EVENT_MOVED_OUT:
    case G_FILE_MONITOR_EVENT_RENAMED:
      followed->changed ();
      break;
    default:
      break;
    }
}

static void
forget_followed (gpointer data, GClosure *closure)
{
  Followed *followed = data;

  g_object_unref (followed->file);
  g_free (followed);
}

void
follow_file (GFile *file, void (*changed) (void))
{
  g_autoptr (GFile) folder = g_file_get_parent (file);
  GFileMonitor *monitor;
  Followed *followed;

  if (g_file_query_file_type (folder, G_FILE_QUERY_INFO_NONE, NULL) != G_FILE_TYPE_DIRECTORY)
    return;
  /* Kept while its folder is there, or for the life of the process. */
  monitor = g_file_monitor_directory (folder, G_FILE_MONITOR_WATCH_MOVES, NULL, NULL);
  if (monitor == NULL)
    return;
  followed = g_new (Followed, 1);
  followed->file = g_object_ref (file);
  followed->changed = changed;
  g_signal_connect_data (monitor, "changed", G_CALLBACK (on_folder_changed), followed, forget_followed, 0);
}

char *
read_followed_file (GFile *file)
{
  g_autofree char *path = g_file_get_path (file);
  struct stat file_stat;
  GString *text;
  char chunk[4096];
  ssize_t count;
  int descriptor;

  /* Non-blocking, so a FIFO in its place is refused below, never waited on. */
  descriptor = open (path, O_RDONLY | O_CLOEXEC | O_NONBLOCK | O_NOCTTY);
  if (descriptor < 0)
    {
      if (errno != ENOENT)
        g_message ("bigstyle: %s: %s", path, g_strerror (errno));
      return NULL;
    }
  if (fstat (descriptor, &file_stat) != 0 || !S_ISREG (file_stat.st_mode)
      || file_stat.st_size > MAX_FOLLOWED_BYTES)
    {
      g_message ("bigstyle: %s: not a regular file of at most %d bytes", path, MAX_FOLLOWED_BYTES);
      close (descriptor);
      return NULL;
    }
  text = g_string_sized_new (file_stat.st_size);
  while ((count = read (descriptor, chunk, sizeof chunk)) != 0)
    {
      if (count < 0 && errno == EINTR)
        continue;
      if (count < 0 || text->len + count > MAX_FOLLOWED_BYTES)
        {
          if (count < 0)
            g_message ("bigstyle: %s: %s", path, g_strerror (errno));
          else
            g_message ("bigstyle: %s: larger than %d bytes", path, MAX_FOLLOWED_BYTES);
          g_string_free (text, TRUE);
          close (descriptor);
          return NULL;
        }
      g_string_append_len (text, chunk, count);
    }
  close (descriptor);
  return g_string_free (text, FALSE);
}
