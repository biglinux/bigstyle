// SPDX-License-Identifier: GPL-3.0-or-later
//! The palette of one program: `bigstyle-gui --app bigterminal --app-name
//! Terminal` offers the system's look and every theme in the palette library.
//! The choice is saved at once, and the program, which watches the file it is
//! kept in, repaints without a restart.

use std::cell::{Cell, RefCell};
use std::path::Path;
use std::rc::Rc;

use adw::prelude::*;
use big_gtk_kit::window_handle;
use bigstyle_ui::colors::report;
use bigstyle_ui::{Style, Theme, command, editor, gallery, status_group, tr};
use gtk::glib;

/// Whether `bigstyle app-scheme` takes `id`: at most 64 lowercase letters,
/// digits, dots, underscores and hyphens, a letter or digit first.
pub(crate) fn is_id(id: &str) -> bool {
    id.len() <= 64
        && id.starts_with(|first: char| first.is_ascii_lowercase() || first.is_ascii_digit())
        && id
            .bytes()
            .all(|byte| matches!(byte, b'a'..=b'z' | b'0'..=b'9' | b'.' | b'_' | b'-'))
}

struct Program {
    id: String,
    /// The palette it wears, `None` for the system's.
    scheme: RefCell<Option<String>>,
}

impl Program {
    /// Give the program `scheme`, or send it back to the system.
    fn wear(self: &Rc<Self>, widget: &gtk::Widget, style: &Style, scheme: Option<String>) {
        if *self.scheme.borrow() == scheme {
            return;
        }
        let before = self.scheme.replace(scheme.clone());
        style.follow_all();
        let args = ["app-scheme".to_owned(), self.id.clone()]
            .into_iter()
            .chain(scheme)
            .collect();
        let (program, widget, redrawn) = (Rc::clone(self), widget.downgrade(), style.clone());
        style.call(args, None, move |answer| {
            if let Err(error) = answer {
                program.scheme.replace(before);
                redrawn.follow_all();
                if let Some(widget) = widget.upgrade() {
                    report(
                        &widget,
                        &tr("The choice could not be saved"),
                        &error.to_string(),
                    );
                }
            }
        });
    }

    fn theme(&self, style: &Style) -> Option<Theme> {
        let scheme = self.scheme.borrow().clone()?;
        style
            .themes()
            .iter()
            .find(|theme| theme.scheme.as_ref() == Some(&scheme))
            .cloned()
    }
}

/// What the program wears, from the file BigStyle keeps the choices in.
fn saved(id: &str) -> Option<String> {
    saved_in(
        &glib::user_config_dir().join("bigstyle/app-schemes.json"),
        id,
    )
}

fn saved_in(path: &Path, id: &str) -> Option<String> {
    let choices = match std::fs::read(path) {
        Ok(choices) => choices,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return None,
        Err(error) => {
            log::warn!("{} was not read: {error}", path.display());
            return None;
        }
    };
    let choices: serde_json::Value = serde_json::from_slice(&choices)
        .inspect_err(|error| log::warn!("{} was not read: {error}", path.display()))
        .ok()?;
    choices["apps"][id].as_str().map(str::to_owned)
}

pub(crate) fn open(app: &adw::Application, id: &str, name: &str, create: bool) {
    let style = Style::new(command::installed);
    let program = Rc::new(Program {
        id: id.to_owned(),
        scheme: RefCell::new(saved(id)),
    });
    let window = adw::ApplicationWindow::builder()
        .application(app)
        .title(tr("Theme for {name}").replace("{name}", name))
        .default_width(760)
        .default_height(640)
        .width_request(360)
        .height_request(420)
        .build();

    style.load_when_active(&window);

    let system = adw::SwitchRow::builder()
        .title(tr("Same as the system"))
        .subtitle(tr("Or choose a theme only for this program"))
        .build();
    {
        let (program, style) = (Rc::clone(&program), style.clone());
        system.connect_active_notify(move |system| {
            if system.is_active() {
                program.wear(system.upcast_ref(), &style, None);
            } else if program.scheme.borrow().is_none() {
                // Leaving the system's look is choosing a theme.
                let shown = system.clone();
                glib::idle_add_local_once(move || shown.set_active(true));
            }
        });
    }
    {
        let program = Rc::clone(&program);
        style.follow(&system, move |system, _| {
            system.set_active(program.scheme.borrow().is_none());
        });
    }
    let choice = adw::PreferencesGroup::new();
    choice.add(&system);
    let mut groups = vec![status_group(&style, None), choice];
    for (title, dark) in [(tr("Light"), false), (tr("Dark"), true)] {
        let group = adw::PreferencesGroup::builder().title(&title).build();
        let (worn, wearer) = (Rc::clone(&program), Rc::clone(&program));
        let weak = group.downgrade();
        group.add(&gallery::themes(
            &style,
            &title,
            move |_, theme| theme.dark == dark && theme.scheme.is_some(),
            move |_, theme| *worn.scheme.borrow() == theme.scheme,
            move |style, theme| {
                if let Some(group) = weak.upgrade() {
                    wearer.wear(group.upcast_ref(), style, theme.scheme.clone());
                }
            },
        ));
        groups.push(group);
    }

    let header = window_handle::header_bar(adw::HeaderBar::builder());
    let make = gtk::Button::with_label(&tr("Create theme…"));
    {
        let (program, style) = (Rc::clone(&program), style.clone());
        make.connect_clicked(move |make| make_theme(make.upcast_ref(), &style, &program));
    }
    let edit = gtk::Button::with_label(&tr("Edit theme…"));
    {
        let (program, style) = (Rc::clone(&program), style.clone());
        edit.connect_clicked(move |edit| {
            if let Some(theme) = program.theme(&style) {
                let wearer = Rc::clone(&program);
                let weak = edit.downgrade();
                editor::edit(edit.upcast_ref(), &style, &theme, move |style, saved| {
                    if let Some(edit) = weak.upgrade() {
                        wearer.wear(edit.upcast_ref(), style, Some(saved.scheme.clone()));
                    }
                });
            }
        });
    }
    {
        let program = Rc::clone(&program);
        style.follow(&edit, move |edit, style| {
            edit.set_visible(program.theme(style).is_some_and(|theme| !theme.builtin));
        });
    }
    header.pack_start(&make);
    header.pack_start(&edit);
    let view = adw::ToolbarView::builder()
        .content(&super::page(groups))
        .build();
    view.add_top_bar(&header);
    window.set_content(Some(&view));

    if create {
        // Once there is a theme to copy.
        let opened = Cell::new(false);
        style.follow(&make, move |make, style| {
            if make.is_mapped() && style.theme().is_some() && !opened.replace(true) {
                make_theme(make.upcast_ref(), style, &program);
            }
        });
    }
    style.load();
    window.present();
}

/// A new theme from what the program wears, put on it.
fn make_theme(widget: &gtk::Widget, style: &Style, program: &Rc<Program>) {
    let Some(theme) = program.theme(style).or_else(|| style.theme()) else {
        return;
    };
    let (wearer, weak) = (Rc::clone(program), widget.downgrade());
    editor::copy(widget, style, &theme, move |style, saved| {
        if let Some(widget) = weak.upgrade() {
            wearer.wear(&widget, style, Some(saved.scheme.clone()));
        }
    });
}

#[cfg(test)]
mod tests {
    /// The shape BigStyle writes `app-schemes.json` in.
    #[test]
    fn saved_choice_is_read_back() {
        let file = std::env::temp_dir().join(format!("app-schemes-{}.json", std::process::id()));
        let choices = r#"{"version": 1, "apps": {"bigterminal": "user-mine"}}"#;
        std::fs::write(&file, choices).expect("written");
        let read = ["bigterminal", "bigfiles"].map(|id| super::saved_in(&file, id));
        std::fs::remove_file(&file).expect("removed");
        assert_eq!(read, [Some("user-mine".to_owned()), None]);
    }

    #[test]
    fn program_ids_as_bigstyle_takes_them() {
        for id in ["bigterminal", "br.com.big_linux-2"] {
            assert!(super::is_id(id), "{id}");
        }
        for id in ["", "Terminal", "a/b", "--json", "ç"] {
            assert!(!super::is_id(id), "{id}");
        }
    }
}
