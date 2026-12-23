// SPDX-License-Identifier: GPL-3.0-or-later
//! The pictures of the choices: a small window, a control and window buttons,
//! painted in a theme's own colors.

use std::cell::RefCell;

use gtk::prelude::*;
use gtk::subclass::prelude::*;
use gtk::{gdk, glib, graphene, gsk};

use crate::style::{Style, Theme};

type Paint = Box<dyn Fn(&gtk::Snapshot, f32, f32)>;

mod imp {
    use super::{Paint, RefCell, glib};
    use gtk::prelude::*;
    use gtk::subclass::prelude::*;

    #[derive(Default)]
    pub struct Picture {
        pub(super) paint: RefCell<Option<Paint>>,
    }

    #[glib::object_subclass]
    impl ObjectSubclass for Picture {
        const NAME: &'static str = "BigStylePicture";
        type Type = super::Picture;
        type ParentType = gtk::Widget;

        fn class_init(class: &mut Self::Class) {
            // The control it illustrates carries the name.
            class.set_accessible_role(gtk::AccessibleRole::Presentation);
        }
    }

    impl ObjectImpl for Picture {}

    impl WidgetImpl for Picture {
        #[expect(
            clippy::cast_precision_loss,
            reason = "a picture is a few hundred pixels wide"
        )]
        fn snapshot(&self, snapshot: &gtk::Snapshot) {
            let widget = self.obj();
            if let Some(paint) = &*self.paint.borrow() {
                paint(snapshot, widget.width() as f32, widget.height() as f32);
            }
        }
    }
}

glib::wrapper! {
    /// A picture painted by a closure over its size.
    pub struct Picture(ObjectSubclass<imp::Picture>)
        @extends gtk::Widget,
        @implements gtk::Accessible, gtk::Buildable, gtk::ConstraintTarget;
}

impl Picture {
    pub(crate) fn new(width: i32, height: i32) -> Self {
        let picture: Self = glib::Object::builder()
            .property("can-target", false)
            .build();
        picture.set_size_request(width, height);
        picture
    }

    pub(crate) fn paint(&self, paint: impl Fn(&gtk::Snapshot, f32, f32) + 'static) {
        self.imp().paint.replace(Some(Box::new(paint)));
        self.queue_draw();
    }

    /// Paint with the colors of the theme `pick` finds, again when it changes.
    pub(crate) fn in_theme(
        &self,
        style: &Style,
        pick: impl Fn(&Style) -> Option<Theme> + 'static,
        paint: impl Fn(&gtk::Snapshot, f32, f32, &Colors) + Clone + 'static,
    ) {
        let painted = RefCell::new(None);
        style.follow(self, move |picture, style| {
            let Some(theme) = pick(style) else {
                return;
            };
            if painted.borrow().as_ref() == Some(&theme) {
                return;
            }
            let (colors, paint) = (Colors::of(&theme), paint.clone());
            picture.paint(move |snapshot, width, height| paint(snapshot, width, height, &colors));
            painted.replace(Some(theme));
        });
    }
}

/// The colors a picture needs, from the theme it stands for.
#[derive(Clone)]
pub(crate) struct Colors {
    window: gdk::RGBA,
    ink: gdk::RGBA,
    header: gdk::RGBA,
    sidebar: gdk::RGBA,
    view: gdk::RGBA,
    button: gdk::RGBA,
    button_ink: gdk::RGBA,
    accent: gdk::RGBA,
    accent_ink: gdk::RGBA,
}

impl Colors {
    pub(crate) fn of(theme: &Theme) -> Self {
        Self::from_roles(|role| theme.worn.get(role).map(String::as_str))
    }

    /// `color` gives each role's `#rrggbb`; one it does not know is left clear.
    pub(crate) fn from_roles<'a>(color: impl Fn(&str) -> Option<&'a str>) -> Self {
        let role = |name: &str| {
            color(name)
                .and_then(|color| gdk::RGBA::parse(color).ok())
                .unwrap_or(gdk::RGBA::TRANSPARENT)
        };
        Self {
            window: role("window_bg_color"),
            ink: role("window_fg_color"),
            header: role("headerbar_bg_color"),
            sidebar: role("sidebar_bg_color"),
            view: role("view_bg_color"),
            button: role("button_bg_color"),
            button_ink: role("button_fg_color"),
            accent: role("accent_bg_color"),
            accent_ink: role("accent_fg_color"),
        }
    }
}

/// How the small window is put together, in the words `bigstyle set` takes.
#[derive(Clone, Copy)]
pub(crate) struct Look {
    pub(crate) finish: &'static str,
    pub(crate) layout: &'static str,
    pub(crate) corners: &'static str,
}

impl Default for Look {
    fn default() -> Self {
        Self {
            finish: "flat",
            layout: "integrated",
            corners: "soft",
        }
    }
}

fn rounded(x: f32, y: f32, width: f32, height: f32, radius: f32) -> gsk::RoundedRect {
    let radius = radius.min(width / 2.0).min(height / 2.0);
    gsk::RoundedRect::from_rect(graphene::Rect::new(x, y, width, height), radius)
}

fn fill(snapshot: &gtk::Snapshot, shape: &gsk::RoundedRect, color: &gdk::RGBA) {
    snapshot.push_rounded_clip(shape);
    snapshot.append_color(color, shape.bounds());
    snapshot.pop();
}

fn border(snapshot: &gtk::Snapshot, shape: &gsk::RoundedRect, color: gdk::RGBA) {
    snapshot.append_border(shape, &[1.0; 4], &[color; 4]);
}

fn mix(base: &gdk::RGBA, over: &gdk::RGBA, amount: f32) -> gdk::RGBA {
    let channel = |base: f32, over: f32| base + (over - base) * amount;
    gdk::RGBA::new(
        channel(base.red(), over.red()),
        channel(base.green(), over.green()),
        channel(base.blue(), over.blue()),
        1.0,
    )
}

/// The corner of a picture's window for each step of `corners`.
fn window_radius(corners: &str) -> f32 {
    match corners {
        "square" => 0.0,
        "soft" => 6.0,
        "round" => 12.0,
        _ => 18.0,
    }
}

/// A button in one finish.
fn button(
    snapshot: &gtk::Snapshot,
    shape: &gsk::RoundedRect,
    face: &gdk::RGBA,
    colors: &Colors,
    finish: &str,
) {
    let bounds = shape.bounds();
    let shade = |alpha| gdk::RGBA::BLACK.with_alpha(alpha);
    let gradient = |stops: &[gsk::ColorStop]| {
        snapshot.push_rounded_clip(shape);
        snapshot.append_linear_gradient(
            bounds,
            &graphene::Point::new(bounds.x(), bounds.y()),
            &graphene::Point::new(bounds.x(), bounds.y() + bounds.height()),
            stops,
        );
        snapshot.pop();
    };
    match finish {
        "tonal" => fill(snapshot, shape, &mix(face, &colors.accent, 0.18)),
        "soft" => {
            snapshot.append_outset_shadow(shape, &shade(0.28), 0.0, 2.0, 0.0, 5.0);
            fill(snapshot, shape, face);
        }
        "moulded" => {
            snapshot.append_outset_shadow(shape, &shade(0.3), 0.0, 1.5, 0.0, 3.0);
            gradient(&[
                gsk::ColorStop::new(0.0, mix(face, &gdk::RGBA::WHITE, 0.25)),
                gsk::ColorStop::new(1.0, mix(face, &gdk::RGBA::BLACK, 0.12)),
            ]);
            snapshot.append_inset_shadow(
                shape,
                &gdk::RGBA::WHITE.with_alpha(0.5),
                0.0,
                1.0,
                0.0,
                0.0,
            );
        }
        "glazed" => {
            gradient(&[
                gsk::ColorStop::new(0.0, mix(face, &gdk::RGBA::WHITE, 0.45)),
                gsk::ColorStop::new(0.5, mix(face, &gdk::RGBA::WHITE, 0.12)),
                gsk::ColorStop::new(0.5, mix(face, &gdk::RGBA::BLACK, 0.06)),
                gsk::ColorStop::new(1.0, mix(face, &gdk::RGBA::WHITE, 0.08)),
            ]);
            border(snapshot, shape, colors.ink.with_alpha(0.25));
        }
        _ => {
            fill(snapshot, shape, face);
            border(snapshot, shape, colors.ink.with_alpha(0.18));
        }
    }
}

/// A line standing for text.
fn text(snapshot: &gtk::Snapshot, x: f32, y: f32, width: f32, color: gdk::RGBA) {
    fill(snapshot, &rounded(x, y, width, 3.0, 1.5), &color);
}

/// A small window: sidebar, header bar, two lines of text and two buttons.
pub(crate) fn window(
    snapshot: &gtk::Snapshot,
    width: f32,
    height: f32,
    colors: &Colors,
    look: Look,
) {
    let radius = window_radius(look.corners);
    let frame = rounded(0.0, 0.0, width, height, radius);
    let side = (width * 0.3).round();
    let bar = 14.0;
    snapshot.push_rounded_clip(&frame);
    match look.layout {
        "floating" => {
            snapshot.append_color(&colors.window, frame.bounds());
            let inner = (radius - 2.0).max(0.0);
            fill(
                snapshot,
                &rounded(4.0, 4.0, side - 4.0, height - 8.0, inner),
                &colors.sidebar,
            );
            let content = rounded(
                side + 4.0,
                bar + 2.0,
                width - side - 8.0,
                height - bar - 6.0,
                inner,
            );
            fill(snapshot, &content, &colors.view);
            border(snapshot, &content, colors.ink.with_alpha(0.12));
        }
        "layers" => {
            snapshot.append_color(&colors.view, frame.bounds());
            let panel = rounded(4.0, 4.0, side - 2.0, height - 8.0, (radius - 2.0).max(0.0));
            snapshot.append_outset_shadow(
                &panel,
                &gdk::RGBA::BLACK.with_alpha(0.3),
                1.0,
                1.0,
                0.0,
                6.0,
            );
            fill(snapshot, &panel, &colors.sidebar);
        }
        _ => {
            snapshot.append_color(&colors.window, frame.bounds());
            snapshot.append_color(
                &colors.sidebar,
                &graphene::Rect::new(0.0, 0.0, side, height),
            );
            snapshot.append_color(
                &colors.header,
                &graphene::Rect::new(side, 0.0, width - side, bar),
            );
        }
    }
    for (line, length) in [(0.0, 0.55), (1.0, 0.4), (2.0, 0.5)] {
        let color = if line == 0.0 {
            colors.accent
        } else {
            colors.ink.with_alpha(0.35)
        };
        text(snapshot, 10.0, 14.0 + line * 9.0, side * length, color);
    }
    let left = side + 12.0;
    let room = width - left - 12.0;
    text(
        snapshot,
        left,
        bar + 10.0,
        room * 0.8,
        colors.ink.with_alpha(0.75),
    );
    text(
        snapshot,
        left,
        bar + 18.0,
        room * 0.55,
        colors.ink.with_alpha(0.4),
    );
    let (tall, wide) = (12.0, room * 0.42);
    let control = radius * 0.6;
    let low = height - tall - 10.0;
    button(
        snapshot,
        &rounded(left, low, wide, tall, control),
        &colors.button,
        colors,
        look.finish,
    );
    button(
        snapshot,
        &rounded(left + room - wide, low, wide, tall, control),
        &colors.accent,
        colors,
        look.finish,
    );
    for dot in 0..3u8 {
        let x = width - 11.0 - f32::from(dot) * 9.0;
        fill(
            snapshot,
            &rounded(x, 5.0, 5.0, 5.0, 2.5),
            &colors.ink.with_alpha(0.4),
        );
    }
    snapshot.pop();
    border(snapshot, &frame, colors.ink.with_alpha(0.2));
}

/// Two buttons in one finish, large enough to see its relief.
pub(crate) fn finish(
    snapshot: &gtk::Snapshot,
    width: f32,
    height: f32,
    colors: &Colors,
    finish: &str,
) {
    let plate = rounded(0.0, 0.0, width, height, 8.0);
    fill(snapshot, &plate, &colors.window);
    let (wide, tall) = ((width - 36.0) / 2.0, 26.0);
    let top = (height - tall) / 2.0;
    for (x, face, ink) in [
        (12.0, &colors.button, &colors.button_ink),
        (24.0 + wide, &colors.accent, &colors.accent_ink),
    ] {
        button(
            snapshot,
            &rounded(x, top, wide, tall, 8.0),
            face,
            colors,
            finish,
        );
        let line = wide * 0.5;
        text(
            snapshot,
            x + (wide - line) / 2.0,
            top + (tall - 3.0) / 2.0,
            line,
            ink.with_alpha(0.85),
        );
    }
    border(snapshot, &plate, colors.ink.with_alpha(0.12));
}

/// The end of a header bar with its three window buttons in one shape.
pub(crate) fn window_buttons(
    snapshot: &gtk::Snapshot,
    width: f32,
    height: f32,
    colors: &Colors,
    shape: &str,
) {
    let plate = rounded(0.0, 0.0, width, height, 8.0);
    let bar = 32.0;
    snapshot.push_rounded_clip(&plate);
    snapshot.append_color(&colors.window, plate.bounds());
    snapshot.append_color(&colors.header, &graphene::Rect::new(0.0, 0.0, width, bar));
    let step = if shape == "integrated" { 32.0 } else { 26.0 };
    let end = if shape == "integrated" {
        width
    } else {
        width - 6.0
    };
    for (place, glyph) in [(3.0, 0), (2.0, 1), (1.0, 2)] {
        let left = end - step * place;
        let back = match shape {
            "circle" => Some(rounded(left + 2.0, bar / 2.0 - 11.0, 22.0, 22.0, 11.0)),
            "square" => Some(rounded(left + 2.0, bar / 2.0 - 11.0, 22.0, 22.0, 6.0)),
            "integrated" if glyph == 2 => Some(rounded(left, 0.0, step, bar, 0.0)),
            _ => None,
        };
        if let Some(back) = back {
            fill(snapshot, &back, &colors.ink.with_alpha(0.12));
        }
        glyph_at(snapshot, glyph, left + step / 2.0, bar / 2.0, &colors.ink);
    }
    snapshot.pop();
    border(snapshot, &plate, colors.ink.with_alpha(0.12));
}

/// Minimize, maximize or close, centered on a point.
fn glyph_at(snapshot: &gtk::Snapshot, glyph: u8, x: f32, y: f32, color: &gdk::RGBA) {
    let path = gsk::PathBuilder::new();
    match glyph {
        0 => {
            path.move_to(x - 4.0, y + 3.0);
            path.line_to(x + 4.0, y + 3.0);
        }
        1 => path.add_rect(&graphene::Rect::new(x - 4.0, y - 4.0, 8.0, 8.0)),
        _ => {
            path.move_to(x - 4.0, y - 4.0);
            path.line_to(x + 4.0, y + 4.0);
            path.move_to(x + 4.0, y - 4.0);
            path.line_to(x - 4.0, y + 4.0);
        }
    }
    snapshot.append_stroke(&path.to_path(), &gsk::Stroke::new(1.5), color);
}
