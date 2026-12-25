// SPDX-License-Identifier: GPL-3.0-or-later
//! How windows and controls are drawn: finish, sidebar, corners, window
//! buttons and transparency.

use adw::prelude::*;
use big_gtk_kit::{slider, tooltip};

use crate::colors::color_button;
use crate::picture::{Look, Picture, finish, window, window_buttons};
use crate::rows::{Tile, control_row, needs, section, switch_row, tile_row, toggle_row};
use crate::style::Style;
use crate::tr;

/// Past this percentage, text over a dark or busy desktop falls under 4.5:1 in
/// most themes.
const SAFE_TRANSPARENCY: f64 = 20.0;

const PARTS: [&str; 4] = [
    "transparency_headerbar",
    "transparency_sidebar",
    "transparency_window",
    "transparency_menus",
];

/// Every group of the page. `blur` offers the compositor's own blur switch
/// where it has one; a desktop that offers it elsewhere leaves it out.
#[must_use]
pub fn page(style: &Style, blur: bool) -> Vec<adw::PreferencesGroup> {
    vec![
        shape_group(style),
        buttons_group(style),
        transparency_group(style, blur),
    ]
}

/// The color of the outline big-compositor draws around the window in use, for
/// the page that sets the outline's line and glow. Hidden elsewhere.
#[must_use]
pub fn outline_color_row(style: &Style) -> adw::ActionRow {
    frame_color_row(
        style,
        "outline_color",
        "accent",
        [
            tr("Outline color"),
            tr("Choose the outline color"),
            tr("Follow the accent color"),
            tr("The accent color"),
        ],
        |style| style.value("accent_color"),
    )
}

/// The color of the shadows big-compositor draws under windows and menus, for
/// the page that sets their size and strength. Hidden elsewhere.
#[must_use]
pub fn shadow_color_row(style: &Style) -> adw::ActionRow {
    frame_color_row(
        style,
        "shadow_color",
        "theme",
        [
            tr("Shadow color"),
            tr("Choose the shadow color"),
            tr("Follow the theme"),
            tr("The theme's own"),
        ],
        |_| Some("#000000".to_owned()),
    )
}

/// A color of the window frames: `followed` until one is chosen. `words` are the
/// title, what its color button and the way back do, and what `followed` means.
fn frame_color_row(
    style: &Style,
    key: &'static str,
    followed: &'static str,
    [title, choose, back, own]: [String; 4],
    shown_while_followed: fn(&Style) -> Option<String>,
) -> adw::ActionRow {
    let row = control_row(&title, "");
    let follow = tooltip::icon_button("edit-undo-symbolic", &back, &["flat"]);
    follow.set_valign(gtk::Align::Center);
    let color = color_button(style, &choose, &tr("Another color"), key, move |style| {
        style
            .value(key)
            .filter(|color| color.starts_with('#'))
            .or_else(|| shown_while_followed(style))
    });
    {
        let (style, color) = (style.clone(), color.downgrade());
        follow.connect_clicked(move |_| {
            style.set(key, followed);
            // The button hides: the focus stays on the row.
            if let Some(color) = color.upgrade() {
                color.grab_focus();
            }
        });
    }
    row.add_suffix(&color);
    row.add_suffix(&follow);
    let follows = move |style: &Style| style.value(key).is_none_or(|color| color == followed);
    style.follow(&follow, move |button, style| {
        button.set_visible(!follows(style));
    });
    style.follow(&row, move |row, style| {
        row.set_subtitle(&if follows(style) {
            own.clone()
        } else {
            tr("A color of its own")
        });
    });
    needs(style, &row, key);
    row
}

/// A small window as it is with `look`, in the colors in use.
fn sample(style: &Style, look: Look) -> gtk::Widget {
    let picture = Picture::new(148, 92);
    picture.in_theme(
        style,
        Style::theme,
        move |snapshot, width, height, colors| {
            window(snapshot, width, height, colors, look);
        },
    );
    picture.upcast()
}

fn shape_group(style: &Style) -> adw::PreferencesGroup {
    let group = section(
        style,
        &tr("Windows and buttons"),
        "",
        &["style", "layout", "corners"],
    );
    let finishes = [
        ("flat", tr("Flat"), tr("No shadow, no relief")),
        ("tonal", tr("Tonal"), tr("A tint of the accent")),
        ("soft", tr("Soft"), tr("A soft shadow")),
        ("moulded", tr("Molded"), tr("Shaped from the window")),
        ("glazed", tr("Glazed"), tr("A shine on the upper half")),
    ]
    .into_iter()
    .map(|(value, name, note)| {
        let picture = Picture::new(132, 60);
        picture.in_theme(
            style,
            Style::theme,
            move |snapshot, width, height, colors| {
                finish(snapshot, width, height, colors, value);
            },
        );
        Tile {
            value: value.to_owned(),
            name,
            note,
            picture: picture.upcast(),
        }
    })
    .collect();
    group.add(&tile_row(
        style,
        "style",
        &tr("Finish"),
        &tr("How buttons, bars and menus take shape"),
        finishes,
    ));
    let layouts = [
        ("integrated", tr("Integrated")),
        ("floating", tr("Floating panels")),
        ("layers", tr("Layers")),
    ]
    .into_iter()
    .map(|(layout, name)| Tile {
        value: layout.to_owned(),
        name,
        note: String::new(),
        picture: sample(
            style,
            Look {
                layout,
                corners: "round",
            },
        ),
    })
    .collect();
    group.add(&tile_row(
        style,
        "layout",
        &tr("Sidebar and content"),
        &tr("How a window's sidebar sits beside its content"),
        layouts,
    ));
    let corners = [
        ("square", tr("Square")),
        ("soft", tr("Soft")),
        ("round", tr("Round")),
        ("very-round", tr("Very round")),
    ]
    .into_iter()
    .map(|(corners, name)| Tile {
        value: corners.to_owned(),
        name,
        note: String::new(),
        picture: sample(
            style,
            Look {
                corners,
                ..Look::default()
            },
        ),
    })
    .collect();
    group.add(&tile_row(
        style,
        "corners",
        &tr("Corners"),
        &tr("How round windows, buttons and fields are"),
        corners,
    ));
    group
}

fn buttons_group(style: &Style) -> adw::PreferencesGroup {
    let group = section(
        style,
        &tr("Window buttons"),
        &tr("Minimize, maximize and close."),
        &["window_buttons", "window_button_size"],
    );
    let shapes = [
        ("circle", tr("Circle")),
        ("square", tr("Rounded square")),
        ("icon", tr("Icon only")),
        ("integrated", tr("In the bar")),
    ]
    .into_iter()
    .map(|(shape, name)| {
        let picture = Picture::new(132, 60);
        picture.in_theme(
            style,
            Style::theme,
            move |snapshot, width, height, colors| {
                window_buttons(snapshot, width, height, colors, shape);
            },
        );
        Tile {
            value: shape.to_owned(),
            name,
            note: String::new(),
            picture: picture.upcast(),
        }
    })
    .collect();
    group.add(&tile_row(
        style,
        "window_buttons",
        &tr("Shape of the window buttons"),
        "",
        shapes,
    ));
    group.add(&toggle_row(
        style,
        &tr("Size of the window buttons"),
        "",
        &[
            ("small", tr("Small")),
            ("normal", tr("Normal")),
            ("large", tr("Large")),
        ],
        |_| "window_button_size",
    ));
    group
}

fn transparency_group(style: &Style, blur: bool) -> adw::PreferencesGroup {
    let group = section(
        style,
        &tr("Transparency"),
        &tr("How much of the desktop shows behind each part."),
        &PARTS,
    );
    let more = adw::SwitchRow::builder()
        .title(tr("Allow more than {percent}%").replace("{percent}", "20"))
        .subtitle(tr("Text can become hard to read over a busy desktop"))
        .use_markup(false)
        .build();
    let names = [tr("Header bar"), tr("Sidebar"), tr("Content"), tr("Menus")];
    for (key, name) in PARTS.into_iter().zip(names) {
        group.add(&transparency_row(style, key, &name, &more));
    }
    if blur {
        let row = switch_row(style, "blur", &tr("Blur"), "");
        style.follow(&row, |row, style| {
            let reduced = style.value("effects_reduced").as_deref() == Some("true");
            row.set_subtitle(&if reduced {
                tr("Off while the desktop reduces visual effects")
            } else {
                tr("Softens what shows through")
            });
        });
        group.add(&row);
    }
    style.follow(&more, |more, style| {
        let past = PARTS
            .into_iter()
            .filter_map(|key| style.value(key)?.parse::<f64>().ok())
            .any(|percent| percent > SAFE_TRANSPARENCY);
        // A level past the limit keeps the way to it open.
        if past {
            more.set_active(true);
        }
        more.set_sensitive(style.answered() && !past);
    });
    group.add(&more);
    group
}

fn transparency_row(
    style: &Style,
    key: &'static str,
    title: &str,
    more: &adw::SwitchRow,
) -> adw::ActionRow {
    let scale = slider::with_range(gtk::Orientation::Horizontal, 0.0, SAFE_TRANSPARENCY, 1.0);
    scale.set_width_request(240);
    scale.set_valign(gtk::Align::Center);
    scale.update_property(&[gtk::accessible::Property::Label(title)]);
    more.bind_property("active", &scale.adjustment(), "upper")
        .transform_to(|_, more: bool| Some(if more { 100.0 } else { SAFE_TRANSPARENCY }))
        .sync_create()
        .build();
    let percent = gtk::Label::builder()
        .css_classes(["dimmed", "numeric"])
        .width_chars(4)
        .xalign(1.0)
        .build();
    {
        let (style, percent) = (style.clone(), percent.clone());
        scale.connect_value_changed(move |scale| {
            let value = format!("{:.0}", scale.value());
            percent.set_label(&format!("{value}%"));
            // Clamped by the limit the switch sets, not by the person.
            let limited = style
                .value(key)
                .and_then(|now| now.parse::<f64>().ok())
                .is_some_and(|now| now > scale.adjustment().upper());
            if style.answered() && !limited {
                style.set_at_rest(key, value);
            }
        });
    }
    percent.set_label("0%");
    let (switch, on_bar) = (
        more.downgrade(),
        matches!(key, "transparency_headerbar" | "transparency_sidebar"),
    );
    style.follow(&scale, move |scale, style| {
        let Some(value) = style.value(key).and_then(|value| value.parse::<f64>().ok()) else {
            return;
        };
        if value > scale.adjustment().upper()
            && let Some(switch) = switch.upgrade()
        {
            switch.set_active(true);
        }
        // The bars lie on the window: they can be no more transparent than it.
        let window = style
            .value("transparency_window")
            .filter(|_| on_bar)
            .and_then(|value| value.parse::<f64>().ok());
        // GTK clamps the value to the fill level: a higher one goes first.
        if let Some(window) = window
            && window > scale.fill_level()
        {
            scale.set_fill_level(window);
        }
        scale.set_value(value);
        if let Some(window) = window {
            scale.set_show_fill_level(true);
            scale.set_restrict_to_fill_level(true);
            scale.set_fill_level(window);
        }
    });
    let row = control_row(title, "");
    row.add_suffix(&scale);
    row.add_suffix(&percent);
    needs(style, &row, key);
    row
}
