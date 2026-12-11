/* The `ext-background-effect-v1` half of the GTK 3 module's blur: the module
 * finds a window's surface and content, this asks the compositor to blur
 * behind it. */

#pragma once

#include <cairo.h>
#include <glib-object.h>
#include <wayland-client.h>

/* Read `bigstyle/blur.ini` from the user's configuration and return whether
 * windows are blurred: FALSE without the file, where BigStyle's theme lets
 * nothing through, and under `Windows=false`, where only its menus do. `menus`
 * is whether menus and popovers are translucent, and so blurred. */
gboolean blur_configure (gboolean *menus);

/* Call `changed` whenever BigStyle rewrites or removes `blur.ini`, and
 * whenever the compositor's blur capability comes or goes, so a running
 * program follows both. */
void blur_watch_settings (void (*changed) (void));

/* Blur the content rectangle of `surface` inside rounded corners, or take the
 * blur away while the compositor offers none. The effect is released with
 * `owner`, the toolkit object that owns the surface. */
void blur_set_region (GObject              *owner,
                      struct wl_display    *display,
                      struct wl_compositor *compositor,
                      struct wl_surface    *surface,
                      int                   x,
                      int                   y,
                      int                   width,
                      int                   height);

/* Take the blur away from a surface `blur_set_region` gave it. */
void blur_clear (GObject *owner, struct wl_surface *surface);
