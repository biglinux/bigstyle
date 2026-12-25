// SPDX-License-Identifier: GPL-3.0-or-later
//! Themes as pictures to choose from.

use std::cell::RefCell;
use std::rc::Rc;

use gtk::prelude::*;

use crate::picture::{Colors, Look, Picture, window};
use crate::rows::{Tile, keep_only_choice, tile, tile_box};
use crate::style::{Style, Theme};

/// A picture for each theme `shows` accepts, made again when the themes or
/// their colors change; hidden while there is none.
///
/// `chosen` says whether a theme is the one in use, and `choose` is called with
/// the one the person picks.
pub fn themes(
    style: &Style,
    label: &str,
    shows: impl Fn(&Style, &Theme) -> bool + 'static,
    chosen: impl Fn(&Style, &Theme) -> bool + 'static,
    choose: impl Fn(&Style, &Theme) + 'static,
) -> gtk::Widget {
    let gallery = tile_box(label);
    let drawn: RefCell<Vec<Theme>> = RefCell::default();
    let (chosen, choose) = (Rc::new(chosen), Rc::new(choose));
    style.follow(&gallery, move |gallery, style| {
        let themes: Vec<Theme> = style
            .themes()
            .iter()
            .filter(|theme| shows(style, theme))
            .cloned()
            .collect();
        gallery.set_visible(!themes.is_empty());
        if *drawn.borrow() == themes {
            return;
        }
        let focused = gallery.focus_child().is_some();
        while let Some(child) = gallery.first_child() {
            gallery.remove(&child);
        }
        let mut first: Option<gtk::CheckButton> = None;
        for theme in &themes {
            let card = card(style, theme, &chosen, &choose);
            card.set_group(first.as_ref());
            if themes.len() == 1 {
                let (style, chosen, theme) = (style.clone(), Rc::clone(&chosen), theme.clone());
                keep_only_choice(&card, move || chosen(&style, &theme));
            }
            gallery.append(&card);
            if focused && card.is_active() {
                card.grab_focus();
            }
            first.get_or_insert(card);
        }
        drawn.replace(themes);
    });
    gallery.upcast()
}

fn card(
    style: &Style,
    theme: &Theme,
    chosen: &Rc<impl Fn(&Style, &Theme) -> bool + 'static>,
    choose: &Rc<impl Fn(&Style, &Theme) + 'static>,
) -> gtk::CheckButton {
    let picture = Picture::new(132, 84);
    let colors = Colors::of(theme);
    picture.paint(move |snapshot, width, height| {
        window(snapshot, width, height, &colors, Look::default());
    });
    let card = tile(&Tile {
        value: String::new(),
        name: theme.name.clone(),
        note: String::new(),
        picture: picture.upcast(),
    });
    {
        let (style, choose, theme) = (style.clone(), Rc::clone(choose), theme.clone());
        let chosen = Rc::clone(chosen);
        card.connect_active_notify(move |card| {
            if card.is_active() && !chosen(&style, &theme) {
                choose(&style, &theme);
            }
        });
    }
    let (chosen, theme) = (Rc::clone(chosen), theme.clone());
    style.follow(&card, move |card, style| {
        card.set_active(chosen(style, &theme))
    });
    card
}
