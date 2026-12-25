// SPDX-License-Identifier: GPL-3.0-or-later
//! The size, the sharpness and the fonts of every program's letters.

use std::collections::BTreeSet;
use std::rc::Rc;

use adw::prelude::*;
use gtk::cairo;
use gtk::pango;

use crate::rows::{
    Tile, keep_only_choice, needs, number_row, section, switch_row, tiles, toggle_row, wide_row,
};
use crate::style::Style;
use crate::tr;

/// Families offered by name when installed; any other stays one click away.
const INTERFACE: [&str; 6] = [
    "Noto Sans Nerd Font",
    "Atkinson Hyperlegible Next",
    "Inter",
    "Cantarell",
    "IBM Plex Sans",
    "DejaVu Sans",
];
const MONOSPACE: [&str; 6] = [
    "Noto Sans Mono",
    "Cascadia Mono",
    "JetBrains Mono",
    "Fira Code",
    "Hack",
    "IBM Plex Mono",
];

/// Every group of the page.
#[must_use]
pub fn page(style: &Style) -> Vec<adw::PreferencesGroup> {
    vec![
        size_group(style),
        fonts_group(style),
        sharpness_group(style),
        screens_group(style),
    ]
}

fn size_group(style: &Style) -> adw::PreferencesGroup {
    let group = section(style, &tr("Size"), "", &["text_points"]);
    let sizes = [
        ("normal", tr("Normal"), 10),
        ("large", tr("Large"), 12),
        ("larger", tr("Larger"), 14),
        ("largest", tr("Largest"), 16),
    ]
    .into_iter()
    .map(|(value, name, points)| {
        let letters = gtk::Label::builder()
            .label("Aa")
            .width_request(100)
            .height_request(56)
            .accessible_role(gtk::AccessibleRole::Presentation)
            .build();
        let attributes = pango::AttrList::new();
        // Twice the size itself: the steps are told apart at a glance.
        attributes.insert(pango::AttrSize::new(points * 2 * pango::SCALE));
        letters.set_attributes(Some(&attributes));
        Tile {
            value: value.to_owned(),
            name,
            note: tr("{size} points").replace("{size}", &points.to_string()),
            picture: letters.upcast(),
        }
    })
    .collect();
    // The step says nothing of a size between two steps.
    let row = wide_row(
        &tr("Text size"),
        &tr("How big the letters are in menus, windows and titles"),
        &tiles(
            style,
            &tr("Text size"),
            sizes,
            |style| {
                let points = style.value("text_points")?;
                let step = match points.as_str() {
                    "10" => "normal",
                    "12" => "large",
                    "14" => "larger",
                    "16" => "largest",
                    _ => return None,
                };
                Some(step.to_owned())
            },
            |style, value| {
                let points = match value {
                    "large" => "12",
                    "larger" => "14",
                    "largest" => "16",
                    _ => "10",
                };
                style.set("text_points", points);
            },
        ),
    );
    needs(style, &row, "text_points");
    group.add(&row);
    group.add(&number_row(
        style,
        "text_points",
        &tr("Another size"),
        &tr("In points"),
        6.0..=24.0,
        0.1,
    ));
    group
}

fn fonts_group(style: &Style) -> adw::PreferencesGroup {
    let group = section(
        style,
        &tr("Fonts"),
        "",
        &[
            "font",
            "document_fonts",
            "monospace_font",
            "monospace_points",
        ],
    );
    group.add(&font_row(
        style,
        "font",
        &tr("Font"),
        &tr("Windows, menus and crisp titles · 0123"),
        &INTERFACE,
        false,
    ));
    group.add(&switch_row(
        style,
        "document_fonts",
        &tr("Also use in documents and pages"),
        &tr("When they do not ask for a font of their own"),
    ));
    group.add(&font_row(
        style,
        "monospace_font",
        &tr("Terminal font"),
        "$ ls ~/Documents   0O 1lI {}=>",
        &MONOSPACE,
        true,
    ));
    group.add(&number_row(
        style,
        "monospace_points",
        &tr("Terminal font size"),
        &tr("In points; it follows the text size"),
        6.0..=24.0,
        0.1,
    ));
    group.add(&crate::font_files::row());
    group
}

/// The families worth offering for `key`, each line written in its own font,
/// and any other.
fn font_row(
    style: &Style,
    key: &'static str,
    title: &str,
    sample: &str,
    families: &'static [&'static str],
    monospace: bool,
) -> adw::ExpanderRow {
    let row = adw::ExpanderRow::builder()
        .title(title)
        .use_markup(false)
        .build();
    let installed: BTreeSet<String> = row
        .pango_context()
        .list_families()
        .iter()
        .map(|family| family.name().to_string())
        .collect();
    let offered: Vec<&str> = families
        .iter()
        .copied()
        .filter(|family| installed.contains(*family))
        .collect();
    let first = gtk::CheckButton::new();
    for family in &offered {
        let check = family_check(style, key, family, &first);
        if offered.len() == 1 {
            let (style, family) = (style.clone(), *family);
            keep_only_choice(&check, move || style.value(key).as_deref() == Some(family));
        }
        row.add_row(&family_row(family, sample, &check));
    }
    let other = adw::ButtonRow::builder()
        .title(tr("Another font…"))
        .start_icon_name("list-add-symbolic")
        .build();
    {
        let (style, title) = (style.clone(), title.to_owned());
        other.connect_activated(move |other| {
            pick_family(other, &style, key, &title, families, monospace);
        });
    }
    row.add_row(&other);
    style.follow(&row, move |row, style| {
        row.set_subtitle(&style.value(key).unwrap_or_default());
    });
    needs(style, &row, key);
    row
}

fn family_check(
    style: &Style,
    key: &'static str,
    family: &'static str,
    group: &gtk::CheckButton,
) -> gtk::CheckButton {
    let check = gtk::CheckButton::builder()
        .group(group)
        .valign(gtk::Align::Center)
        .build();
    check.update_property(&[gtk::accessible::Property::Label(family)]);
    {
        let style = style.clone();
        check.connect_active_notify(move |check| {
            if check.is_active() {
                style.set(key, family);
            }
        });
    }
    style.follow(&check, move |check, style| {
        check.set_active(style.value(key).as_deref() == Some(family));
    });
    check
}

fn family_row(family: &str, sample: &str, check: &gtk::CheckButton) -> adw::ActionRow {
    let attributes = pango::AttrList::new();
    attributes.insert(pango::AttrString::new_family(family));
    let shown = gtk::Label::builder()
        .label(sample)
        .attributes(&attributes)
        .ellipsize(pango::EllipsizeMode::End)
        .css_classes(["dimmed"])
        .accessible_role(gtk::AccessibleRole::Presentation)
        .build();
    let row = adw::ActionRow::builder()
        .title(family)
        .use_markup(false)
        .activatable_widget(check)
        .build();
    row.add_prefix(check);
    row.add_suffix(&shown);
    row
}

fn pick_family(
    row: &adw::ButtonRow,
    style: &Style,
    key: &'static str,
    title: &str,
    families: &'static [&'static str],
    monospace: bool,
) {
    let context = row.pango_context();
    let current = style.value(key).unwrap_or_default();
    let dialog = gtk::FontDialog::builder().title(title).build();
    if monospace {
        let (context, current) = (context.clone(), current.clone());
        // Fontconfig gives some monospace families no spacing, the stock one
        // among them, so Pango calls them proportional.
        dialog.set_filter(Some(&gtk::CustomFilter::new(move |family| {
            family
                .downcast_ref::<pango::FontFamily>()
                .is_some_and(|family| {
                    let name = family.name();
                    families.contains(&name.as_str())
                        || name == current
                        || (family.is_monospace() && writes_latin(family, &context))
                })
        })));
    }
    let chosen = context
        .list_families()
        .into_iter()
        .find(|family| family.name() == current);
    let (parent, style) = (row.root().and_downcast::<gtk::Window>(), style.clone());
    dialog.choose_family(
        parent.as_ref(),
        chosen.as_ref(),
        gtk::gio::Cancellable::NONE,
        move |answer| {
            // An error is the person closing the dialog.
            if let Ok(family) = answer {
                style.set(key, family.name());
            }
        },
    );
}

/// Whether `family` draws Latin letters: fontconfig also calls monospace a
/// color emoji family and symbol families, which draw none.
fn writes_latin(family: &pango::FontFamily, context: &pango::Context) -> bool {
    let (Some(face), Some(fonts)) = (family.face(None), context.font_map()) else {
        return false;
    };
    let mut description = face.describe();
    // A face describes no size, and a font cannot load without one.
    description.set_size(10 * pango::SCALE);
    fonts
        .load_font(context, &description)
        .is_some_and(|font| font.has_char('a'))
}

/// Each way of drawing letters: `smoothing`, `hinting`, and Cairo's hinting.
const SHARPNESS: [(&str, &str, cairo::HintStyle); 4] = [
    ("true", "none", cairo::HintStyle::None),
    ("true", "slight", cairo::HintStyle::Slight),
    ("true", "full", cairo::HintStyle::Full),
    ("false", "full", cairo::HintStyle::Full),
];

fn sharpness_group(style: &Style) -> adw::PreferencesGroup {
    let title = tr("Sharpness");
    let group = section(style, &title, "", &["smoothing", "hinting"]);
    let words = [
        (tr("Gentle"), tr("Truer to the design")),
        (tr("Balanced"), tr("Soft and defined")),
        (tr("Crisp"), tr("Firmer edges")),
        (tr("Unsmoothed"), tr("Visible pixels")),
    ];
    let choices = SHARPNESS
        .into_iter()
        .zip(words)
        .map(|((smoothing, hinting, drawn), (name, note))| Tile {
            value: format!("{smoothing} {hinting}"),
            name,
            note,
            picture: enlarged_letters(style, smoothing == "true", drawn).upcast(),
        })
        .collect();
    let choice = tiles(
        style,
        &title,
        choices,
        |style| {
            if style.value("smoothing")? == "false" {
                // Drawn one way, whatever the hinting kept beside it.
                return Some("false full".to_owned());
            }
            // Medium is drawn as slight.
            let hinting = style.value("hinting")?.replace("medium", "slight");
            Some(format!("true {hinting}"))
        },
        |style, value| {
            if let Some((smoothing, hinting)) = value.split_once(' ') {
                style.set_all(&[("smoothing", smoothing), ("hinting", hinting)]);
            }
        },
    );
    let row = wide_row(
        &tr("Edges of the letters"),
        &tr("Each sample shows the letters enlarged"),
        &choice,
    );
    needs(style, &row, "hinting");
    group.add(&row);
    group
}

/// "Ag" drawn small one way, then shown three times larger, each pixel a square.
fn enlarged_letters(style: &Style, smooth: bool, hinting: cairo::HintStyle) -> gtk::DrawingArea {
    const SCALE: i32 = 3;
    const SIZE: (i32, i32) = (40, 24);
    let area = gtk::DrawingArea::builder()
        .content_width(SIZE.0 * SCALE)
        .content_height(SIZE.1 * SCALE)
        .accessible_role(gtk::AccessibleRole::Presentation)
        .build();
    let drawn = Rc::new(std::cell::RefCell::new(String::new()));
    let family = Rc::clone(&drawn);
    area.set_draw_func(move |area, context, width, height| {
        let letters = || -> Result<cairo::ImageSurface, cairo::Error> {
            let small = cairo::ImageSurface::create(cairo::Format::ARgb32, SIZE.0, SIZE.1)?;
            let pen = cairo::Context::new(&small)?;
            let mut options = cairo::FontOptions::new()?;
            options.set_antialias(if smooth {
                cairo::Antialias::Gray
            } else {
                cairo::Antialias::None
            });
            options.set_hint_style(hinting);
            let layout = pangocairo::functions::create_layout(&pen);
            pangocairo::functions::context_set_font_options(&layout.context(), Some(&options));
            layout.context_changed();
            let mut font = pango::FontDescription::from_string(&family.borrow());
            font.set_weight(pango::Weight::Semibold);
            font.set_absolute_size(f64::from(15 * pango::SCALE));
            layout.set_font_description(Some(&font));
            layout.set_text("Ag");
            let (_, logical) = layout.pixel_extents();
            let ink = area.color();
            pen.set_source_rgba(
                ink.red().into(),
                ink.green().into(),
                ink.blue().into(),
                ink.alpha().into(),
            );
            pen.move_to(
                f64::from(SIZE.0 - logical.width()) / 2.0,
                f64::from(SIZE.1 - logical.height()) / 2.0,
            );
            pangocairo::functions::show_layout(&pen, &layout);
            Ok(small)
        };
        let shown = letters().and_then(|small| {
            context.translate(
                f64::from(width - SIZE.0 * SCALE) / 2.0,
                f64::from(height - SIZE.1 * SCALE) / 2.0,
            );
            context.scale(SCALE.into(), SCALE.into());
            context.set_source_surface(&small, 0.0, 0.0)?;
            context.source().set_filter(cairo::Filter::Nearest);
            context.paint()
        });
        if let Err(error) = shown {
            log::warn!("the letters sample was not drawn: {error}");
        }
    });
    style.follow(&area, move |area, style| {
        let family = style.value("font").unwrap_or_default();
        if *drawn.borrow() != family {
            drawn.replace(family);
            area.queue_draw();
        }
    });
    area
}

fn screens_group(style: &Style) -> adw::PreferencesGroup {
    let group = section(style, &tr("Special screens"), "", &["subpixel", "font_dpi"]);
    let row = adw::ExpanderRow::builder()
        .title(tr("Letters on particular screens"))
        .subtitle(tr("Leave as it is unless you know your screen needs it"))
        .use_markup(false)
        .build();
    let order = toggle_row(
        style,
        &tr("Subpixel order"),
        "",
        &[
            ("none", tr("None")),
            ("rgb", "RGB".to_owned()),
            ("bgr", "BGR".to_owned()),
            ("vrgb", "V-RGB".to_owned()),
            ("vbgr", "V-BGR".to_owned()),
        ],
        |_| "subpixel",
    );
    style.follow(&order, |order, style| {
        order.set_sensitive(style.value("smoothing").as_deref() == Some("true"));
    });
    row.add_row(&order);
    let force = adw::SwitchRow::builder()
        .title(tr("Set the dots per inch"))
        .subtitle(tr(
            "Changes the size of everything; normally the screen decides",
        ))
        .use_markup(false)
        .build();
    let forced = |style: &Style| style.value("font_dpi").is_some_and(|dpi| dpi != "screen");
    {
        let style = style.clone();
        force.connect_active_notify(move |force| {
            if force.is_active() != forced(&style) {
                style.set("font_dpi", if force.is_active() { "96" } else { "screen" });
            }
        });
    }
    style.follow(&force, move |force, style| force.set_active(forced(style)));
    needs(style, &force, "font_dpi");
    row.add_row(&force);
    let dots = number_row(
        style,
        "font_dpi",
        &tr("Dots per inch"),
        &tr("96 is the usual value"),
        96.0..=192.0,
        1.0,
    );
    style.follow(&dots, move |dots, style| dots.set_visible(forced(style)));
    row.add_row(&dots);
    group.add(&row);
    group
}
