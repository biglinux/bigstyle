// SPDX-License-Identifier: GPL-3.0-or-later
//! The theme editor: every color of a theme document, saved as one of the
//! person's themes.

use std::cell::{Cell, RefCell};
use std::rc::Rc;

use adw::prelude::*;
use big_gtk_kit::alert::Alert;
use big_gtk_kit::dialog::Dialog;
use big_gtk_kit::{dropdown, window_handle};
use gtk::gdk;
use serde_json::{Map, Value};

use crate::colors::{hex, report};
use crate::command::Failure;
use crate::picture::{Colors, Look, Picture, window};
use crate::rows::control_row;
use crate::style::{Latest, Style, Theme};
use crate::tr;

/// A theme BigStyle saved.
pub struct Saved {
    /// The name it got, numbered when another theme had it.
    pub name: String,
    /// Its id in the palette library.
    pub scheme: String,
}

/// The roles `--accent` moves together.
const ACCENT_ROLES: [&str; 4] = [
    "accent_color",
    "accent_bg_color",
    "accent_fg_color",
    "highlight_color",
];

/// Every color of a theme document, in the groups the editor shows.
fn color_groups() -> [(String, Vec<(&'static str, String)>); 4] {
    [
        (
            tr("Core colors"),
            vec![
                ("accent_color", tr("Accent")),
                ("accent_bg_color", tr("Accent background")),
                ("accent_fg_color", tr("Accent text")),
                ("window_bg_color", tr("Window background")),
                ("window_fg_color", tr("Window text")),
            ],
        ),
        (
            tr("Surfaces"),
            vec![
                ("view_bg_color", tr("View background")),
                ("view_fg_color", tr("View text")),
                ("card_bg_color", tr("Card background")),
                ("card_fg_color", tr("Card text")),
                ("dialog_bg_color", tr("Dialog background")),
                ("dialog_fg_color", tr("Dialog text")),
                ("popover_bg_color", tr("Menu background")),
                ("popover_fg_color", tr("Menu text")),
            ],
        ),
        (
            tr("Navigation and controls"),
            vec![
                ("headerbar_bg_color", tr("Header bar background")),
                ("headerbar_fg_color", tr("Header bar text")),
                ("headerbar_backdrop_color", tr("Inactive header bar")),
                ("sidebar_bg_color", tr("Sidebar background")),
                ("sidebar_fg_color", tr("Sidebar text")),
                ("button_bg_color", tr("Button background")),
                ("button_fg_color", tr("Button text")),
            ],
        ),
        (
            tr("Status colors"),
            vec![
                ("destructive_bg_color", tr("Destructive")),
                ("success_bg_color", tr("Success")),
                ("warning_bg_color", tr("Warning")),
                ("highlight_color", tr("Highlight")),
                ("red_1", tr("Red")),
                ("green_1", tr("Green")),
                ("yellow_1", tr("Yellow")),
                ("blue_1", tr("Blue")),
                ("orange_1", tr("Orange")),
                ("purple_1", tr("Purple")),
            ],
        ),
    ]
}

fn terminal_names() -> [String; 16] {
    [
        tr("Black"),
        tr("Red"),
        tr("Green"),
        tr("Yellow"),
        tr("Blue"),
        tr("Magenta"),
        tr("Cyan"),
        tr("White"),
        tr("Bright black"),
        tr("Bright red"),
        tr("Bright green"),
        tr("Bright yellow"),
        tr("Bright blue"),
        tr("Bright magenta"),
        tr("Bright cyan"),
        tr("Bright white"),
    ]
}

/// Edit `theme`, one of the person's own, in place; `saved` is called with it.
pub fn edit(
    parent: &gtk::Widget,
    style: &Style,
    theme: &Theme,
    saved: impl Fn(&Style, &Saved) + 'static,
) {
    open(parent, style, theme, Some(theme.name.clone()), saved);
}

/// Make a new theme from a copy of `theme`; `saved` is called with it.
pub fn copy(
    parent: &gtk::Widget,
    style: &Style,
    theme: &Theme,
    saved: impl Fn(&Style, &Saved) + 'static,
) {
    open(parent, style, theme, None, saved);
}

/// Read the document of `theme`, then show it.
fn open(
    parent: &gtk::Widget,
    style: &Style,
    theme: &Theme,
    replaced: Option<String>,
    saved: impl Fn(&Style, &Saved) + 'static,
) {
    let (parent, style_then, theme) = (parent.downgrade(), style.clone(), theme.clone());
    style.call(
        // A name can start with a hyphen.
        vec!["show-theme".to_owned(), "--".to_owned(), theme.name.clone()],
        None,
        move |printed| {
            let Some(parent) = parent.upgrade() else {
                return;
            };
            let document = printed.and_then(|printed| {
                serde_json::from_str::<Map<String, Value>>(&printed)
                    .map_err(|error| Failure::Printed(error.to_string()))
            });
            match document {
                Ok(document) => {
                    present(
                        &parent,
                        &style_then,
                        document,
                        theme.terminal,
                        replaced,
                        saved,
                    );
                }
                Err(error) => report(
                    &parent,
                    &tr("The theme could not be read"),
                    &error.to_string(),
                ),
            }
        },
    );
}

/// Save `document` as a new theme, or over the one named `replaced`.
pub(crate) fn save(
    style: &Style,
    document: String,
    replaced: Option<&str>,
    done: impl FnOnce(Result<Saved, Failure>) + 'static,
) {
    let mut args = vec!["save-theme".to_owned(), "-".to_owned()];
    if let Some(name) = replaced {
        args.push(format!("--replace={name}"));
    }
    let listed = style.clone();
    style.call(args, Some(document), move |answer| {
        let saved = answer.and_then(|printed| {
            serde_json::from_str::<Value>(&printed)
                .ok()
                .and_then(|saved| {
                    Some(Saved {
                        name: saved["name"].as_str()?.to_owned(),
                        scheme: saved["scheme"].as_str()?.to_owned(),
                    })
                })
                .ok_or(Failure::Printed(printed))
        });
        if saved.is_ok() {
            listed.themes_changed();
        }
        done(saved);
    });
}

struct Editor {
    /// The document as it was read; what the controls say is laid over it.
    document: Map<String, Value>,
    /// The sixteen terminal colors shown first. Left as they are, a theme
    /// without its own keeps drawing them from its other colors.
    terminal: Vec<String>,
    name: adw::EntryRow,
    mode: adw::ComboRow,
    colors: Vec<(&'static str, gtk::ColorDialogButton)>,
    terminal_buttons: Vec<gtk::ColorDialogButton>,
    /// Save, or Create: it waits for a name, and for the accent being worked out.
    keep: gtk::Button,
    /// Set while an accent moves its roles, which would each redraw the map.
    settling: Cell<bool>,
    accent_asked: Latest,
    accenting: Cell<bool>,
    saving: Cell<bool>,
}

impl Editor {
    /// The document the controls describe.
    fn edited(&self) -> Map<String, Value> {
        let mut document = self.document.clone();
        document.insert("name".into(), self.name.text().trim().into());
        let mode = if self.mode.selected() == 1 {
            "dark"
        } else {
            "light"
        };
        document.insert("variant".into(), mode.into());
        let colors: Map<String, Value> = self
            .colors
            .iter()
            .map(|(role, button)| ((*role).to_owned(), hex(&button.rgba()).into()))
            .collect();
        document.insert("colors".into(), colors.into());
        let terminal: Vec<String> = self
            .terminal_buttons
            .iter()
            .map(|button| hex(&button.rgba()))
            .collect();
        if terminal != self.terminal {
            document.insert("terminal_colors".into(), terminal.into());
        }
        document
    }

    fn allow_saving(&self) {
        let named = !self.name.text().trim().is_empty();
        self.keep.set_sensitive(named && !self.accenting.get());
    }

    fn unsaved(&self) -> bool {
        self.edited() != self.document
    }
}

fn color_button(title: &str, color: &str) -> gtk::ColorDialogButton {
    let button = gtk::ColorDialogButton::new(Some(
        gtk::ColorDialog::builder()
            .title(title)
            .with_alpha(false)
            .build(),
    ));
    button.set_valign(gtk::Align::Center);
    button.update_property(&[gtk::accessible::Property::Label(title)]);
    if let Ok(color) = gdk::RGBA::parse(color) {
        button.set_rgba(&color);
    }
    button
}

fn color_row(title: &str, subtitle: &str, button: &gtk::ColorDialogButton) -> adw::ActionRow {
    let row = control_row(title, subtitle);
    row.add_suffix(button);
    row.set_activatable_widget(Some(button));
    row
}

fn present(
    parent: &gtk::Widget,
    style: &Style,
    mut document: Map<String, Value>,
    terminal: Vec<String>,
    replaced: Option<String>,
    saved: impl Fn(&Style, &Saved) + 'static,
) {
    let source = document["name"].as_str().unwrap_or_default().to_owned();
    if replaced.is_none() {
        let copy = tr("{name} copy").replace("{name}", &source);
        document.insert("name".into(), copy.into());
    }
    let color_of = |role: &str| {
        document
            .get("colors")
            .and_then(|colors| colors.get(role))
            .and_then(Value::as_str)
            .unwrap_or_default()
            .to_owned()
    };
    let page = adw::PreferencesPage::new();
    let map = Picture::new(320, 190);
    map.set_halign(gtk::Align::Center);
    let shown = adw::PreferencesGroup::new();
    shown.add(&map);
    page.add(&shown);

    let name = adw::EntryRow::builder()
        .title(tr("Name"))
        .text(document["name"].as_str().unwrap_or_default())
        .build();
    let mode = dropdown::choice_row(&tr("Listed under"), &[&tr("Light"), &tr("Dark")]);
    mode.set_selected(u32::from(document["variant"] == "dark"));
    let accent = color_button(&tr("Accent color"), &color_of("accent_bg_color"));
    let identity = adw::PreferencesGroup::new();
    identity.add(&name);
    identity.add(&mode);
    identity.add(&color_row(
        &tr("Accent color"),
        &tr("Changes the four accent colors together"),
        &accent,
    ));
    page.add(&identity);

    let mut colors = Vec::new();
    for (title, roles) in color_groups() {
        let list = adw::ExpanderRow::builder().title(title).build();
        for (role, title) in roles {
            let button = color_button(&title, &color_of(role));
            list.add_row(&color_row(&title, "", &button));
            colors.push((role, button));
        }
        let group = adw::PreferencesGroup::new();
        group.add(&list);
        page.add(&group);
    }
    let sixteen = adw::ExpanderRow::builder()
        .title(tr("Terminal colors"))
        .subtitle(tr("The sixteen colors a terminal uses for text"))
        .build();
    let terminal_buttons: Vec<_> = terminal_names()
        .iter()
        .zip(&terminal)
        .map(|(title, color)| {
            let button = color_button(title, color);
            sixteen.add_row(&color_row(title, "", &button));
            button
        })
        .collect();
    let group = adw::PreferencesGroup::new();
    group.add(&sixteen);
    page.add(&group);

    let (title, action) = if replaced.is_some() {
        (tr("Edit theme"), tr("Save"))
    } else {
        (
            tr("New theme from {name}").replace("{name}", &source),
            tr("Create"),
        )
    };
    let keep = gtk::Button::builder()
        .label(action)
        .css_classes(["suggested-action"])
        .build();
    let editor = Rc::new(Editor {
        document,
        terminal,
        name,
        mode,
        colors,
        terminal_buttons,
        keep,
        settling: Cell::new(false),
        accent_asked: Latest::default(),
        accenting: Cell::new(false),
        saving: Cell::new(false),
    });
    let cancel = gtk::Button::with_label(&tr("Cancel"));
    let header = window_handle::header_bar(
        adw::HeaderBar::builder()
            .show_start_title_buttons(false)
            .show_end_title_buttons(false),
    );
    header.pack_start(&cancel);
    header.pack_end(&editor.keep);
    let view = adw::ToolbarView::builder().content(&page).build();
    view.add_top_bar(&header);
    let dialog = Dialog::builder(Some(parent))
        .title(title)
        .content_width(640)
        .content_height(640)
        .child(&view)
        .build();

    draw_map(&editor, &map);
    follow_accent(&editor, &accent, &map, style);
    ask_before_closing(&editor, &dialog, &cancel);
    keep_when_named(&editor);
    save_on_click(&editor, &dialog, &view, style, replaced, saved);
    dialog.present();
}

/// Paint the map in the colors chosen, again as they change.
fn draw_map(editor: &Rc<Editor>, map: &Picture) {
    paint_map(editor, map);
    for (_, button) in &editor.colors {
        let (editor, map) = (Rc::downgrade(editor), map.downgrade());
        button.connect_rgba_notify(move |_| {
            if let (Some(editor), Some(map)) = (editor.upgrade(), map.upgrade())
                && !editor.settling.get()
            {
                paint_map(&editor, &map);
            }
        });
    }
}

fn paint_map(editor: &Editor, map: &Picture) {
    let chosen: Vec<(&str, String)> = editor
        .colors
        .iter()
        .map(|(role, button)| (*role, hex(&button.rgba())))
        .collect();
    let colors = Colors::from_roles(|role| {
        chosen
            .iter()
            .find(|(name, _)| *name == role)
            .map(|(_, color)| color.as_str())
    });
    map.paint(move |snapshot, width, height| {
        window(snapshot, width, height, &colors, Look::default());
    });
}

/// One accent sets its four roles as BigStyle does, readable on this theme.
fn follow_accent(
    editor: &Rc<Editor>,
    accent: &gtk::ColorDialogButton,
    map: &Picture,
    style: &Style,
) {
    let (editor, map, style) = (Rc::downgrade(editor), map.downgrade(), style.clone());
    accent.connect_rgba_notify(move |accent| {
        let Some(now) = editor.upgrade() else {
            return;
        };
        let (editor, map) = (Rc::downgrade(&now), map.clone());
        let args = [
            "show-theme",
            "--profile",
            "-",
            "--accent",
            &hex(&accent.rgba()),
        ]
        .map(str::to_owned);
        let question = now.accent_asked.ask();
        now.accenting.set(true);
        now.allow_saving();
        let asked = now.edited();
        let document = Value::Object(asked.clone()).to_string();
        let accent = accent.downgrade();
        style.call(args.to_vec(), Some(document), move |answer| {
            let (Some(editor), Some(map)) = (editor.upgrade(), map.upgrade()) else {
                return;
            };
            if !editor.accent_asked.is(question) {
                return;
            }
            editor.accenting.set(false);
            editor.allow_saving();
            let accented = match answer {
                Ok(printed) => serde_json::from_str::<Value>(&printed).unwrap_or_default(),
                Err(error) => {
                    if let Some(accent) = accent.upgrade() {
                        report(
                            &accent,
                            &tr("The accent could not be used"),
                            &error.to_string(),
                        );
                    }
                    return;
                }
            };
            editor.settling.set(true);
            for (role, button) in &editor.colors {
                // One chosen by hand meanwhile is newer than the answer.
                if ACCENT_ROLES.contains(role)
                    && asked["colors"][*role] == hex(&button.rgba())
                    && let Some(color) = accented["colors"][*role]
                        .as_str()
                        .and_then(|color| gdk::RGBA::parse(color).ok())
                {
                    button.set_rgba(&color);
                }
            }
            editor.settling.set(false);
            paint_map(&editor, &map);
        });
    });
}

fn keep_when_named(editor: &Rc<Editor>) {
    editor.allow_saving();
    let named = Rc::downgrade(editor);
    editor.name.connect_changed(move |_| {
        if let Some(editor) = named.upgrade() {
            editor.allow_saving();
        }
    });
}

/// Escape and Cancel ask first when they would throw changes away.
fn ask_before_closing(editor: &Rc<Editor>, dialog: &Dialog, cancel: &gtk::Button) {
    dialog.set_can_close(false);
    {
        let dialog = dialog.downgrade();
        cancel.connect_clicked(move |_| {
            if let Some(dialog) = dialog.upgrade() {
                dialog.close();
            }
        });
    }
    // Held by the attempt's handler, which goes when the dialog closes.
    let (held, weak) = (Rc::clone(editor), dialog.downgrade());
    let attempt = dialog.connect_close_attempt(move |over| {
        let Some(dialog) = weak.upgrade() else {
            return;
        };
        if held.saving.get() {
            // It closes once the theme is saved.
            return;
        }
        if !held.unsaved() {
            dialog.force_close();
            return;
        }
        let alert = Alert::new(
            Some(over),
            Some(&tr("Discard your changes?")),
            Some(&tr("The changes you made to this theme are not saved.")),
        );
        alert.add_responses(&[("keep", &tr("Keep editing")), ("discard", &tr("Discard"))]);
        alert
            .dialog()
            .set_response_appearance("discard", adw::ResponseAppearance::Destructive);
        alert.set_default_response(Some("keep"));
        alert.dialog().set_close_response("keep");
        alert.choose(move |answer| {
            if answer == "discard" {
                dialog.force_close();
            }
        });
    });
    // The dialog is used again for another opening.
    let attempt = RefCell::new(Some(attempt));
    dialog.connect_closed(move |dialog| {
        if let Some(attempt) = attempt.take() {
            dialog.disconnect(attempt);
        }
    });
}

fn save_on_click(
    editor: &Rc<Editor>,
    dialog: &Dialog,
    view: &adw::ToolbarView,
    style: &Style,
    replaced: Option<String>,
    saved: impl Fn(&Style, &Saved) + 'static,
) {
    let (weak, dialog, view, style, saved) = (
        Rc::downgrade(editor),
        dialog.downgrade(),
        view.downgrade(),
        style.clone(),
        Rc::new(saved),
    );
    editor.keep.connect_clicked(move |_| {
        let (Some(now), Some(shown)) = (weak.upgrade(), view.upgrade()) else {
            return;
        };
        // What is changed from here on would not be in the file.
        now.saving.set(true);
        shown.set_sensitive(false);
        let document = Value::Object(now.edited()).to_string();
        let (editor, dialog, view, saved, wearer) = (
            weak.clone(),
            dialog.clone(),
            view.clone(),
            Rc::clone(&saved),
            style.clone(),
        );
        save(
            &style,
            document,
            replaced.as_deref(),
            move |answer| match answer {
                Ok(theme) => {
                    if let Some(dialog) = dialog.upgrade() {
                        dialog.force_close();
                    }
                    saved(&wearer, &theme);
                }
                Err(error) => {
                    if let (Some(editor), Some(view)) = (editor.upgrade(), view.upgrade()) {
                        editor.saving.set(false);
                        view.set_sensitive(true);
                        report(&view, &tr("The theme was not saved"), &error.to_string());
                    }
                }
            },
        );
    });
}
