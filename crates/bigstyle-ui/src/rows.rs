// SPDX-License-Identifier: GPL-3.0-or-later
//! What the pages are made of: groups that restore themselves, and the rows
//! that show and change one of BigStyle's keys.

use std::rc::Rc;

use adw::prelude::*;
use big_gtk_kit::tooltip;

use crate::style::{Said, Style};
use crate::tr;

/// The line that says why BigStyle did not answer or refused a change, or what it
/// left out, hidden while there is nothing to say. `install` offers to install a
/// missing BigStyle, where the program can. The window calls [`Style::load_when_active`]
/// once for all its pages.
#[must_use]
pub fn status_group(style: &Style, install: Option<fn()>) -> adw::PreferencesGroup {
    let line = adw::ActionRow::builder()
        .use_markup(false)
        .subtitle_selectable(true)
        .build();
    line.add_prefix(&gtk::Image::from_icon_name("dialog-warning-symbolic"));
    let button = |label: String| {
        gtk::Button::builder()
            .label(label)
            .valign(gtk::Align::Center)
            .build()
    };
    let get = button(tr("Install…"));
    if let Some(install) = install {
        get.connect_clicked(move |_| install());
    }
    let retry = button(tr("Try again"));
    {
        let style = style.clone();
        retry.connect_clicked(move |_| style.load());
    }
    line.add_suffix(&get);
    line.add_suffix(&retry);
    let group = adw::PreferencesGroup::builder().visible(false).build();
    group.add(&line);
    style.follow(&get, move |get, style| {
        get.set_visible(install.is_some() && style.missing());
    });
    style.follow(&retry, |retry, style| {
        retry.set_visible(matches!(style.said(), Said::Missing | Said::Unread(_)));
    });
    style.follow(&group, |group, style| {
        group.set_visible(style.said() != Said::Nothing)
    });
    let shown = std::cell::RefCell::new(Said::Nothing);
    style.follow(&line, move |line, style| {
        let said = style.said();
        if *shown.borrow() == said {
            return;
        }
        let (title, subtitle) = match &said {
            Said::Nothing => (String::new(), String::new()),
            Said::Missing => (
                tr("BigStyle is not installed"),
                tr("It sets the colors, letters and icons of every program."),
            ),
            Said::Unread(why) => (tr("BigStyle did not say what is in use"), why.clone()),
            Said::Refused(why) => (tr("BigStyle did not make that change"), why.clone()),
            Said::Warned(why) => (tr("BigStyle could not do everything"), why.clone()),
        };
        line.set_title(&title);
        line.set_subtitle(&subtitle);
        if said != Said::Nothing {
            line.announce(&title, gtk::AccessibleAnnouncementPriority::Medium);
        }
        shown.replace(said);
    });
    group
}

/// A group that offers to put `keys` back while any is away from its default,
/// and hides while BigStyle is missing.
pub(crate) fn section(
    style: &Style,
    title: &str,
    description: &str,
    keys: &'static [&'static str],
) -> adw::PreferencesGroup {
    let group = adw::PreferencesGroup::builder()
        .title(title)
        .description(description)
        .build();
    let restore = tooltip::icon_button(
        "edit-undo-symbolic",
        &tr("Restore {group}").replace("{group}", title),
        &["flat"],
    );
    restore.set_valign(gtk::Align::Center);
    {
        let (style, group) = (style.clone(), group.downgrade());
        restore.connect_clicked(move |button| {
            let focused = button.has_focus();
            style.restore(keys);
            // The button hides: the focus goes on to what it restored.
            if focused && let Some(group) = group.upgrade() {
                group.child_focus(gtk::DirectionType::TabForward);
            }
        });
    }
    style.follow(&restore, move |restore, style| {
        restore.set_visible(style.changed(keys));
    });
    group.set_header_suffix(Some(&restore));
    style.follow(&group, |group, style| group.set_visible(!style.missing()));
    group
}

/// Show `widget` while BigStyle has `key` here, and let it answer once
/// BigStyle did.
pub(crate) fn needs(style: &Style, widget: &impl IsA<gtk::Widget>, key: &'static str) {
    style.follow(widget.upcast_ref::<gtk::Widget>(), move |widget, style| {
        widget.set_visible(!style.answered() || style.value(key).is_some());
        widget.set_sensitive(style.answered());
    });
}

/// A row whose title stands above what it holds, for content as wide as the card.
pub(crate) fn wide_row(
    title: &str,
    subtitle: &str,
    child: &impl IsA<gtk::Widget>,
) -> adw::PreferencesRow {
    let content = gtk::Box::builder()
        .orientation(gtk::Orientation::Vertical)
        .spacing(12)
        .margin_top(16)
        .margin_bottom(16)
        .margin_start(16)
        .margin_end(16)
        .build();
    let words = gtk::Box::new(gtk::Orientation::Vertical, 4);
    words.append(
        &gtk::Label::builder()
            .label(title)
            .xalign(0.0)
            .wrap(true)
            .build(),
    );
    if !subtitle.is_empty() {
        words.append(
            &gtk::Label::builder()
                .label(subtitle)
                .xalign(0.0)
                .wrap(true)
                .css_classes(["caption", "dimmed"])
                .build(),
        );
    }
    content.append(&words);
    content.append(child);
    adw::PreferencesRow::builder()
        .title(title)
        .use_markup(false)
        .activatable(false)
        .focusable(false)
        .child(&content)
        .build()
}

/// One choice of [`tiles`].
pub(crate) struct Tile {
    pub(crate) value: String,
    pub(crate) name: String,
    pub(crate) note: String,
    pub(crate) picture: gtk::Widget,
}

/// Every choice at once, each a picture over its name, wrapping when they do
/// not fit. A radio group: Tab reaches the chosen one, the arrows move.
pub(crate) fn tiles(
    style: &Style,
    label: &str,
    choices: Vec<Tile>,
    chosen: impl Fn(&Style) -> Option<String> + 'static,
    choose: impl Fn(&Style, &str) + 'static,
) -> adw::WrapBox {
    let row = tile_box(label);
    let (chosen, choose) = (Rc::new(chosen), Rc::new(choose));
    let mut first: Option<gtk::CheckButton> = None;
    let only = choices.len() == 1;
    for choice in choices {
        let tile = tile(&choice);
        tile.set_group(first.as_ref());
        {
            let (style, choose, value) = (style.clone(), Rc::clone(&choose), choice.value.clone());
            let chosen = Rc::clone(&chosen);
            tile.connect_active_notify(move |tile| {
                // Showing the choice in force turns a tile on too.
                if tile.is_active() && chosen(&style).as_ref() != Some(&value) {
                    choose(&style, &value);
                }
            });
        }
        if only {
            let (style, chosen, value) = (style.clone(), Rc::clone(&chosen), choice.value.clone());
            keep_only_choice(&tile, move || chosen(&style).as_ref() == Some(&value));
        }
        let chosen = Rc::clone(&chosen);
        style.follow(&tile, move |tile, style| {
            tile.set_active(chosen(style).as_ref() == Some(&choice.value));
        });
        row.append(&tile);
        first.get_or_insert(tile);
    }
    row
}

/// Keep the only choice there is on while it is the one in use: a click turns a
/// radio button without a group off, as it does a check box.
pub(crate) fn keep_only_choice(button: &gtk::CheckButton, chosen: impl Fn() -> bool + 'static) {
    button.connect_active_notify(move |button| {
        if !button.is_active() && chosen() {
            button.set_active(true);
        }
    });
}

/// The box tiles wrap in.
pub(crate) fn tile_box(label: &str) -> adw::WrapBox {
    let row = adw::WrapBox::builder()
        .child_spacing(12)
        .line_spacing(12)
        .accessible_role(gtk::AccessibleRole::RadioGroup)
        .build();
    row.update_property(&[gtk::accessible::Property::Label(label)]);
    row
}

/// A radio drawn as a card: a picture, a name and an optional line under it.
pub(crate) fn tile(choice: &Tile) -> gtk::CheckButton {
    let content = gtk::Box::new(gtk::Orientation::Vertical, 8);
    content.append(&choice.picture);
    let words = gtk::Box::new(gtk::Orientation::Vertical, 0);
    let line = |text: &str, classes: &[&str]| {
        gtk::Label::builder()
            .label(text)
            .justify(gtk::Justification::Center)
            .wrap(true)
            .max_width_chars(16)
            .css_classes(classes)
            .build()
    };
    words.append(&line(&choice.name, &[]));
    if !choice.note.is_empty() {
        words.append(&line(&choice.note, &["caption", "dimmed"]));
    }
    content.append(&words);
    let tile = gtk::CheckButton::builder()
        .child(&content)
        .css_classes(["bigstyle-tile"])
        .build();
    tile.update_property(&[gtk::accessible::Property::Label(&choice.name)]);
    if !choice.note.is_empty() {
        tile.update_property(&[gtk::accessible::Property::Description(&choice.note)]);
    }
    tile
}

/// The tiles of one key in a row of their own.
pub(crate) fn tile_row(
    style: &Style,
    key: &'static str,
    title: &str,
    subtitle: &str,
    choices: Vec<Tile>,
) -> adw::PreferencesRow {
    let row = wide_row(
        title,
        subtitle,
        &tiles(
            style,
            title,
            choices,
            move |style| style.value(key),
            move |style, value| style.set(key, value),
        ),
    );
    needs(style, &row, key);
    row
}

/// A few short choices side by side at the end of a row. `key` says which key
/// they stand for now.
pub(crate) fn toggle_row(
    style: &Style,
    title: &str,
    subtitle: &str,
    choices: &[(&'static str, String)],
    key: impl Fn(&Style) -> &'static str + 'static,
) -> adw::ActionRow {
    let toggles = adw::ToggleGroup::builder()
        .valign(gtk::Align::Center)
        .build();
    for (value, name) in choices {
        toggles.add(
            adw::Toggle::builder()
                .name(*value)
                .label(name.as_str())
                .build(),
        );
    }
    toggles.update_property(&[gtk::accessible::Property::Label(title)]);
    let key = Rc::new(key);
    {
        let (style, key) = (style.clone(), Rc::clone(&key));
        toggles.connect_active_name_notify(move |toggles| {
            if let Some(value) = toggles.active_name() {
                style.set(key(&style), value);
            }
        });
    }
    style.follow(&toggles, move |toggles, style| {
        toggles.set_active_name(style.value(key(style)).as_deref());
        toggles.set_sensitive(style.answered());
    });
    let row = control_row(title, subtitle);
    row.add_suffix(&toggles);
    row
}

/// A row whose controls are the Tab stops, not the row.
pub(crate) fn control_row(title: &str, subtitle: &str) -> adw::ActionRow {
    adw::ActionRow::builder()
        .title(title)
        .subtitle(subtitle)
        .use_markup(false)
        .focusable(false)
        .build()
}

/// A switch over a key that is `true` or `false`.
pub(crate) fn switch_row(
    style: &Style,
    key: &'static str,
    title: &str,
    subtitle: &str,
) -> adw::SwitchRow {
    let row = adw::SwitchRow::builder()
        .title(title)
        .subtitle(subtitle)
        .use_markup(false)
        .build();
    {
        let style = style.clone();
        row.connect_active_notify(move |row| {
            if style.answered() {
                style.set(key, row.is_active().to_string());
            }
        });
    }
    style.follow(&row, move |row, style| {
        row.set_active(style.value(key).as_deref() == Some("true"));
    });
    needs(style, &row, key);
    row
}

/// A number field over a key, in steps of `step`.
pub(crate) fn number_row(
    style: &Style,
    key: &'static str,
    title: &str,
    subtitle: &str,
    range: std::ops::RangeInclusive<f64>,
    step: f64,
) -> adw::ActionRow {
    let field = gtk::SpinButton::with_range(*range.start(), *range.end(), step);
    field.set_digits(u32::from(step < 1.0));
    field.set_valign(gtk::Align::Center);
    field.update_property(&[gtk::accessible::Property::Label(title)]);
    {
        let style = style.clone();
        field.connect_value_changed(move |field| {
            if style.answered() {
                style.set_at_rest(key, tenths(field.value()));
            }
        });
    }
    style.follow(&field, move |field, style| {
        if let Some(value) = style.value(key).and_then(|value| value.parse().ok()) {
            field.set_value(value);
        }
    });
    let row = control_row(title, subtitle);
    row.add_suffix(&field);
    needs(style, &row, key);
    row
}

/// `value` as BigStyle prints it: in tenths, a whole number without them.
fn tenths(value: f64) -> String {
    let tenths = (value * 10.0).round() / 10.0;
    format!("{tenths}")
}

#[cfg(test)]
mod tests {
    #[test]
    fn sizes_spelled_as_bigstyle_does() {
        assert_eq!(super::tenths(10.0), "10");
        assert_eq!(super::tenths(10.299_999), "10.3");
        assert_eq!(super::tenths(96.0), "96");
    }
}
