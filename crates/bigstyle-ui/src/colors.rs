// SPDX-License-Identifier: GPL-3.0-or-later
//! Light or dark, the accent color and the theme every program wears.

use adw::prelude::*;
use big_gtk_kit::alert::Alert;
use big_gtk_kit::file_dialog::{self, FileRequest};
use big_gtk_kit::task::spawn_blocking_result;
use gtk::{gdk, gio, glib};

use crate::picture::{Look, Picture, window};
use crate::rows::{Tile, control_row, section, switch_row, tile_row, toggle_row, wide_row};
use crate::style::{Style, hold};
use crate::{editor, gallery, tr};

/// A theme document is far smaller; BigStyle refuses one past its own limit.
const MAX_THEME_BYTES: u64 = 1024 * 1024;

/// Every group of the page. `under_mode` goes right under the choice of light or
/// dark: a desktop's own say in it, such as following the hour.
#[must_use]
pub fn page(style: &Style, under_mode: Option<&gtk::Widget>) -> Vec<adw::PreferencesGroup> {
    vec![
        colors_group(style, under_mode),
        themes_group(style),
        own_group(style),
    ]
}

fn colors_group(style: &Style, under_mode: Option<&gtk::Widget>) -> adw::PreferencesGroup {
    let group = section(
        style,
        &tr("Colors"),
        "",
        &["accent", "light_intensity", "dark_intensity"],
    );
    let modes = [("light", tr("Light"), false), ("dark", tr("Dark"), true)]
        .into_iter()
        .map(|(value, name, dark)| {
            let picture = Picture::new(196, 120);
            picture.in_theme(
                style,
                move |style| style.theme_in(dark),
                |snapshot, width, height, colors| {
                    window(snapshot, width, height, colors, Look::default());
                },
            );
            Tile {
                value: value.to_owned(),
                name,
                note: String::new(),
                picture: picture.upcast(),
            }
        })
        .collect();
    group.add(&tile_row(style, "mode", &tr("Light or dark"), "", modes));
    if let Some(row) = under_mode {
        group.add(row);
    }
    group.add(&accent_row(style));
    let intensity = toggle_row(
        style,
        &tr("Intensity"),
        &tr("How light or dark the backgrounds are"),
        &[
            ("soft", tr("Soft")),
            ("normal", tr("Normal")),
            ("strong", tr("Strong")),
        ],
        |style| {
            if style.value("mode").as_deref() == Some("dark") {
                "dark_intensity"
            } else {
                "light_intensity"
            }
        },
    );
    group.add(&intensity);
    group
}

/// The accents `bigstyle set accent=` names, each with the class of its color.
fn accents() -> [(&'static str, String); 9] {
    [
        ("blue", tr("Blue")),
        ("teal", tr("Teal")),
        ("green", tr("Green")),
        ("yellow", tr("Yellow")),
        ("orange", tr("Orange")),
        ("red", tr("Red")),
        ("pink", tr("Pink")),
        ("purple", tr("Purple")),
        ("slate", tr("Slate")),
    ]
}

fn accent_row(style: &Style) -> adw::PreferencesRow {
    let title = tr("Accent color");
    let swatches = adw::WrapBox::builder()
        .child_spacing(8)
        .line_spacing(8)
        .accessible_role(gtk::AccessibleRole::RadioGroup)
        .build();
    swatches.update_property(&[gtk::accessible::Property::Label(&title)]);
    let own = gtk::CheckButton::builder()
        .child(&gtk::Label::new(Some(&tr("The theme's own"))))
        .css_classes(["bigstyle-tile"])
        .valign(gtk::Align::Center)
        .build();
    let choose = |swatch: &gtk::CheckButton, value: &'static str| {
        let style = style.clone();
        swatch.connect_active_notify(move |swatch| {
            if swatch.is_active() {
                style.set("accent", value);
            }
        });
    };
    choose(&own, "theme");
    style.follow(&own, |own, style| {
        own.set_active(style.value("accent").as_deref() == Some("theme"));
    });
    swatches.append(&own);
    for (value, name) in accents() {
        let button = swatch(&name, value);
        button.set_group(Some(&own));
        choose(&button, value);
        style.follow(&button, move |button, style| {
            button.set_active(style.value("accent").as_deref() == Some(value));
        });
        swatches.append(&button);
    }
    swatches.append(&custom_swatch(style));
    let row = wide_row(&title, &tr("Buttons, selections and links"), &swatches);
    style.follow(&row, |row, style| row.set_sensitive(style.answered()));
    row
}

/// A round radio in the color its class names.
fn swatch(name: &str, class: &str) -> gtk::CheckButton {
    let button = gtk::CheckButton::builder()
        .child(&gtk::Image::from_icon_name("object-select-symbolic"))
        .css_classes(["bigstyle-swatch", class])
        .valign(gtk::Align::Center)
        .build();
    big_gtk_kit::tooltip::name_control(&button, name);
    button
}

/// The way to a color without a name, holding it once chosen.
fn custom_swatch(style: &Style) -> gtk::ColorDialogButton {
    let button = color_button(
        style,
        &tr("Choose the accent color"),
        &tr("Another color"),
        "accent",
        |style| {
            style
                .value("accent")
                .filter(|named| named.starts_with('#'))
                .or_else(|| style.value("accent_color"))
        },
    );
    style.follow(&button, move |button, style| {
        let named = style.value("accent");
        let custom = named.is_some_and(|name| name == "custom" || name.starts_with('#'));
        if custom {
            button.add_css_class("bigstyle-chosen");
        } else {
            button.remove_css_class("bigstyle-chosen");
        }
    });
    button
}

/// A button holding the color `shown` gives, whose choice goes to `key`.
pub(crate) fn color_button(
    style: &Style,
    dialog: &str,
    name: &str,
    key: &'static str,
    shown: impl Fn(&Style) -> Option<String> + Copy + 'static,
) -> gtk::ColorDialogButton {
    let button = gtk::ColorDialogButton::new(Some(
        gtk::ColorDialog::builder()
            .title(dialog)
            .with_alpha(false)
            .build(),
    ));
    button.set_valign(gtk::Align::Center);
    big_gtk_kit::tooltip::name_control(&button, name);
    let shown = move |style: &Style| gdk::RGBA::parse(shown(style)?).ok();
    {
        let style = style.clone();
        button.connect_rgba_notify(move |button| {
            let chosen = button.rgba();
            if shown(&style).is_some_and(|now| hex(&now) != hex(&chosen)) {
                style.set(key, hex(&chosen));
            }
        });
    }
    style.follow(&button, move |button, style| {
        if let Some(color) = shown(style) {
            button.set_rgba(&color);
        }
    });
    button
}

/// `color` as `#rrggbb`.
pub(crate) fn hex(color: &gdk::RGBA) -> String {
    #[expect(
        clippy::cast_possible_truncation,
        clippy::cast_sign_loss,
        reason = "clamped to 0..=255 before the cast"
    )]
    let channel = |value: f32| (value.clamp(0.0, 1.0) * 255.0).round() as u8;
    format!(
        "#{:02x}{:02x}{:02x}",
        channel(color.red()),
        channel(color.green()),
        channel(color.blue())
    )
}

fn themes_group(style: &Style) -> adw::PreferencesGroup {
    let title = tr("Themes");
    let group = section(style, &title, "", &[]);
    group.add(&gallery::themes(
        style,
        &title,
        |style, theme| {
            theme.builtin && theme.dark == (style.value("mode").as_deref() == Some("dark"))
        },
        |style, theme| style.value("theme").as_ref() == Some(&theme.name),
        |style, theme| style.set("theme", theme.name.as_str()),
    ));
    group
}

fn own_group(style: &Style) -> adw::PreferencesGroup {
    let title = tr("Your themes");
    let group = section(style, &title, "", &["flatpak"]);
    let gallery = gallery::themes(
        style,
        &title,
        |_, theme| !theme.builtin,
        |style, theme| style.value("theme").as_ref() == Some(&theme.name),
        |style, theme| style.set("theme", theme.name.as_str()),
    );
    gallery.set_margin_bottom(12);
    group.add(&gallery);

    let edit = action_row(
        style,
        "document-edit-symbolic",
        &tr("Edit the current one…"),
        edit_current,
    );
    style.follow(&edit, |edit, style| edit.set_visible(wears_own(style)));
    group.add(&edit);
    group.add(&action_row(
        style,
        "list-add-symbolic",
        &tr("Create from the current one…"),
        create_from_current,
    ));
    group.add(&action_row(
        style,
        "document-open-symbolic",
        &tr("Import from a file…"),
        import,
    ));
    group.add(&action_row(
        style,
        "document-save-symbolic",
        &tr("Export the current one…"),
        export,
    ));
    let flatpak = switch_row(style, "flatpak", &tr("Also use in Flatpak apps"), "");
    style.follow(&flatpak, |flatpak, style| {
        let refused = style.value("flatpak_refused").map(|paths| {
            tr("Your Flatpak permissions keep apps from reading {paths}").replace("{paths}", &paths)
        });
        flatpak.set_subtitle(&refused.unwrap_or_default());
        flatpak.set_sensitive(
            style.answered() && style.value("flatpak_grantable").as_deref() != Some("false"),
        );
    });
    group.add(&flatpak);
    group
}

/// Whether the theme in use is one of the person's own, which can be edited.
#[must_use]
pub fn wears_own(style: &Style) -> bool {
    style.theme().is_some_and(|theme| !theme.builtin)
}

/// Edit the theme in use, if it is one of the person's own, in a dialog over the
/// window `parent` is in.
pub fn edit_current(parent: &gtk::Widget, style: &Style) {
    if let Some(theme) = style.theme().filter(|theme| !theme.builtin) {
        editor::edit(parent, style, &theme, wear);
    }
}

/// Make a new theme from a copy of the one in use, in a dialog over the window
/// `parent` is in.
pub fn create_from_current(parent: &gtk::Widget, style: &Style) {
    if let Some(theme) = style.theme() {
        editor::copy(parent, style, &theme, wear);
    }
}

fn wear(style: &Style, saved: &editor::Saved) {
    style.set_all(&[("theme", &saved.name), ("accent", "theme")]);
}

fn action_row(
    style: &Style,
    icon: &str,
    title: &str,
    run: impl Fn(&gtk::Widget, &Style) + 'static,
) -> adw::ActionRow {
    let row = control_row(title, "");
    row.set_focusable(true);
    row.set_activatable(true);
    row.add_prefix(&gtk::Image::from_icon_name(icon));
    {
        let style = style.clone();
        row.connect_activated(move |row| run(row.upcast_ref(), &style));
    }
    style.follow(&row, |row, style| row.set_sensitive(style.answered()));
    row
}

/// Say `why` in a dialog over the window `widget` is in.
pub fn report(widget: &impl IsA<gtk::Widget>, heading: &str, why: &str) {
    let alert = Alert::new(Some(widget), Some(heading), Some(why));
    alert.add_response("close", &tr("Close"));
    alert.present();
}

fn window_of(widget: &gtk::Widget) -> Option<gtk::Window> {
    widget.root().and_downcast()
}

/// Ask for a theme file and wear it as one of the person's own.
pub fn import(row: &gtk::Widget, style: &Style) {
    let request = FileRequest::open_file()
        .titled(tr("Import a theme"))
        .offering_suffixes(tr("BigStyle themes"), &["json"]);
    let (parent, row, style) = (window_of(row), row.downgrade(), style.clone());
    file_dialog::present(parent.as_ref(), request, move |answer| {
        let Some(path) = file_dialog::local_path(answer) else {
            return;
        };
        let held = hold();
        let failed = move |why: &str| {
            if let Some(row) = row.upgrade() {
                report(&row, &tr("The theme was not imported"), why);
            }
        };
        spawn_blocking_result(
            move || read_theme(&path),
            move |read| {
                match read {
                    Ok(document) => {
                        let adopt = style.clone();
                        editor::save(&style, document, None, move |saved| match saved {
                            Ok(saved) => wear(&adopt, &saved),
                            Err(error) => failed(&error.to_string()),
                        });
                    }
                    Err(error) => failed(&error.to_string()),
                }
                drop(held);
            },
        );
    });
}

fn read_theme(path: &std::path::Path) -> std::io::Result<String> {
    use std::io::Read;

    let mut document = String::new();
    std::fs::File::open(path)?
        .take(MAX_THEME_BYTES)
        .read_to_string(&mut document)?;
    Ok(document)
}

/// Ask where to write the document of the theme in use.
pub fn export(row: &gtk::Widget, style: &Style) {
    let Some(name) = style.value("theme") else {
        return;
    };
    let request = FileRequest::save_file(format!("{}.json", name.replace('/', "-")))
        .titled(tr("Export the theme"));
    let (parent, row, style) = (window_of(row), row.downgrade(), style.clone());
    file_dialog::present(parent.as_ref(), request, move |answer| {
        let file = match answer {
            Ok(Some(file)) => file,
            Ok(None) => return,
            Err(error) => {
                log::warn!("no file dialog answered: {error}");
                return;
            }
        };
        let failed = move |why: &str| {
            if let Some(row) = row.upgrade() {
                report(&row, &tr("The theme was not exported"), why);
            }
        };
        let held = hold();
        style.call(
            vec!["show-theme".to_owned()],
            None,
            move |document| match document {
                Ok(document) => file.replace_contents_async(
                    document.into_bytes(),
                    None,
                    false,
                    gio::FileCreateFlags::REPLACE_DESTINATION,
                    gio::Cancellable::NONE,
                    move |written: Result<_, (_, glib::Error)>| {
                        if let Err((_, error)) = written {
                            failed(error.message());
                        }
                        drop(held);
                    },
                ),
                Err(error) => failed(&error.to_string()),
            },
        );
    });
}
