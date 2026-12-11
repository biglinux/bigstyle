/* big-compositor's window corners, as the `config.toml` it watches and applies
 * at once sets them, for the GTK 3 module. The compositor draws every window's
 * shadow and sides around its geometry; GTK 3 windows draw their own corners,
 * so the module gives them the compositor's with a stylesheet above every
 * other: the square outline BigStyle writes beside its stylesheet, or the
 * radius read here (`window_frame_css`), and no shadow. GTK 4 windows wear
 * BigStyle's `bigstyle-frame.css` (`window_frame_css` in `gtk.py`). */

#pragma once

#include <gio/gio.h>

/* Read the keys, then call `changed` whenever the frame changes, and whenever
 * the square outline is replaced while the windows are square. Only in
 * big-compositor's session: the keys are that compositor's own, and under
 * another the windows keep their theme's. */
void window_frame_watch (void (*changed) (void));

/* The stylesheet that frames GTK 3 windows: the square outline while the
 * windows are square, which a missing outline (a restore) leaves out, or their
 * radius where the file sets one, then a transparent band in place of the
 * shadow. Freed by the caller. */
char *window_frame_css (void);
