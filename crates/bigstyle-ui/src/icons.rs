// SPDX-License-Identifier: GPL-3.0-or-later
//! The icon set every program shows, each one drawn in its own icons.

use std::cell::Cell;
use std::rc::Rc;

use adw::prelude::*;
use gtk::glib;

use crate::rows::{Tile, section, tiles};
use crate::style::Style;
use crate::tr;

/// Icons every set draws.
const SAMPLES: [&str; 6] = [
    "folder",
    "user-home",
    "text-x-generic",
    "image-x-generic",
    "audio-x-generic",
    "user-trash",
];
const SAMPLE_SIZE: i32 = 32;

/// Every group of the page.
#[must_use]
pub fn page(style: &Style) -> Vec<adw::PreferencesGroup> {
    let group = section(
        style,
        &tr("Icons"),
        &tr("The pictures of folders, files and programs."),
        &[],
    );
    // Listed once the page is in sight: a set's index costs tens of
    // milliseconds and megabytes.
    let asked = Rc::new(Cell::new(false));
    {
        let (style, asked) = (style.clone(), Rc::clone(&asked));
        group.connect_map(move |group| list_sets(group, &style, &asked));
    }
    style.follow(&group, move |group, style| list_sets(group, style, &asked));
    vec![group]
}

/// Fill `group` with the icon sets, unless they are `asked` for already; a call
/// that failed is made again when the page next shows or BigStyle is read.
fn list_sets(group: &adw::PreferencesGroup, style: &Style, asked: &Rc<Cell<bool>>) {
    if !group.is_mapped() || !style.answered() || asked.replace(true) {
        return;
    }
    let (listed, shown, asked) = (group.downgrade(), style.clone(), Rc::clone(asked));
    style.call(
        vec!["icon-sets".to_owned(), "--json".to_owned()],
        None,
        move |answer| {
            let Some(group) = listed.upgrade() else {
                return;
            };
            match answer.map(|printed| sets(&printed)) {
                Ok(Some(sets)) if !sets.is_empty() => {
                    group.add(&gallery(&shown, &group.title(), sets));
                }
                Ok(Some(_)) => group.set_description(Some(&tr("No icon set is installed."))),
                Ok(None) => {
                    log::warn!("BigStyle listed the icon sets in another form");
                    asked.set(false);
                }
                Err(error) => {
                    log::warn!("BigStyle did not list the icon sets: {error}");
                    asked.set(false);
                }
            }
        },
    );
}

/// Each set's name and the name it calls itself.
fn sets(printed: &str) -> Option<Vec<(String, String)>> {
    let printed: Vec<serde_json::Value> = serde_json::from_str(printed).ok()?;
    printed
        .iter()
        .map(|set| {
            Some((
                set["name"].as_str()?.to_owned(),
                set["label"].as_str()?.to_owned(),
            ))
        })
        .collect()
}

fn gallery(style: &Style, title: &str, sets: Vec<(String, String)>) -> adw::WrapBox {
    let choices = sets
        .into_iter()
        .map(|(value, name)| Tile {
            picture: samples(&value).upcast(),
            value,
            name,
            note: String::new(),
        })
        .collect();
    tiles(
        style,
        title,
        choices,
        |style| style.value("icons"),
        |style, value| style.set("icons", value),
    )
}

/// A few icons of `set`, drawn one set per idle so the window answers meanwhile.
fn samples(set: &str) -> gtk::Grid {
    let grid = gtk::Grid::builder()
        .row_spacing(12)
        .column_spacing(16)
        .halign(gtk::Align::Center)
        .margin_top(4)
        .build();
    let images: Vec<gtk::Image> = SAMPLES
        .iter()
        .zip(0..)
        .map(|(_, place)| {
            let image = gtk::Image::builder().pixel_size(SAMPLE_SIZE).build();
            grid.attach(&image, place % 3, place / 3, 1, 1);
            image
        })
        .collect();
    grid.set_accessible_role(gtk::AccessibleRole::Presentation);
    let (set, grid_shown) = (set.to_owned(), grid.downgrade());
    glib::idle_add_local_once(move || {
        let Some(grid) = grid_shown.upgrade() else {
            return;
        };
        let theme = gtk::IconTheme::new();
        theme.set_theme_name(Some(&set));
        for (image, name) in images.iter().zip(SAMPLES) {
            image.set_paintable(Some(&theme.lookup_icon(
                name,
                &[],
                SAMPLE_SIZE,
                grid.scale_factor(),
                gtk::TextDirection::None,
                gtk::IconLookupFlags::empty(),
            )));
        }
    });
    grid
}
