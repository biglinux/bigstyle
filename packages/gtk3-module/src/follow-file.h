/* Following a file that BigStyle or big-compositor replaces in one rename. */

#pragma once

#include <gio/gio.h>

/* Call `changed` whenever `file` is written, replaced or removed; one rename
 * may call it several times. A file whose folder is missing, at start or once
 * removed, is not followed: GLib would look for the folder every few seconds
 * for the life of the process, and the next start picks it up. */
void follow_file (GFile *file, void (*changed) (void));

/* The contents of `file`, freed by the caller, or NULL where it is missing,
 * as a restore leaves it, or unreadable, not a regular file or past 1 MiB,
 * which is reported. */
char *read_followed_file (GFile *file);
