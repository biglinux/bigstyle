// SPDX-License-Identifier: GPL-3.0-or-later
//! What BigStyle says is in use, and the changes on their way to it.

use std::cell::{Cell, RefCell};
use std::collections::BTreeMap;
use std::path::PathBuf;
use std::rc::Rc;

use big_gtk_kit::task::spawn_blocking_result;
use gtk::glib;
use gtk::prelude::*;
use serde_json::Value;

use crate::command::{Failure, run};

/// BigStyle's settings by key, each value spelled as `bigstyle set` takes it.
type Values = BTreeMap<String, String>;

/// One theme, as `bigstyle themes --json` lists it.
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Theme {
    /// The name `bigstyle set theme=` takes.
    pub name: String,
    /// Whether it is a dark theme.
    pub dark: bool,
    /// Whether it came with BigStyle; the others are the person's.
    pub builtin: bool,
    /// The same theme in the other scheme.
    pub sibling: Option<String>,
    /// Its id in the palette library, which `bigstyle app-scheme` takes.
    pub scheme: Option<String>,
    /// Its colors by role, with the person's accent and intensity.
    pub worn: BTreeMap<String, String>,
    /// The sixteen colors a terminal wearing it shows.
    pub terminal: Vec<String>,
}

/// What the line at the top of a page says, if anything.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) enum Said {
    Nothing,
    /// BigStyle is not on `PATH`.
    Missing,
    /// `current` failed, in these words: no control has a true value to show.
    Unread(String),
    /// A change was refused, in these words.
    Refused(String),
}

/// BigStyle as the pages of one window see it: each value it uses, the themes,
/// and one change at a time on its way, off the main loop.
///
/// Changes made while a call runs wait, the latest value of each key winning,
/// and BigStyle is read again once nothing waits.
#[derive(Clone)]
pub struct Style(Rc<Inner>);

struct Inner {
    find: Box<dyn Fn() -> Option<PathBuf>>,
    /// What BigStyle said last, with the changes still on their way laid over it.
    shown: RefCell<Option<Values>>,
    defaults: RefCell<Values>,
    themes: RefCell<Rc<[Theme]>>,
    /// What the themes' worn colors were listed with; `None` until a page
    /// shows themes.
    themes_for: RefCell<Option<String>>,
    themes_asked: Latest,
    themes_wanted: Cell<bool>,
    queued: RefCell<Values>,
    busy: Cell<bool>,
    reading: Cell<bool>,
    said: RefCell<Said>,
    follows: RefCell<Vec<Follow>>,
}

/// Tells the answer to the last question from one overtaken on its way: calls
/// run side by side and can end in another order.
#[derive(Default)]
pub(crate) struct Latest(Cell<u64>);

impl Latest {
    /// Number a question as the last one asked.
    pub(crate) fn ask(&self) -> u64 {
        self.0.update(|asked| asked + 1);
        self.0.get()
    }

    /// Whether nothing was asked after `question`.
    pub(crate) fn is(&self, question: u64) -> bool {
        self.0.get() == question
    }
}

/// A window and the handler watching it.
type Watched = (glib::WeakRef<gtk::Window>, glib::SignalHandlerId);

/// Draws the state again; false once its widget is gone.
type Follow = Rc<dyn Fn() -> bool>;

impl Style {
    /// BigStyle as `find` finds it, usually [`crate::command::installed`]; asked
    /// again at each call, so installing it while a page is open is enough.
    #[must_use]
    pub fn new(find: impl Fn() -> Option<PathBuf> + 'static) -> Self {
        Self(Rc::new(Inner {
            find: Box::new(find),
            shown: RefCell::default(),
            defaults: RefCell::default(),
            themes: RefCell::new(Rc::new([])),
            themes_for: RefCell::default(),
            themes_asked: Latest::default(),
            themes_wanted: Cell::new(false),
            queued: RefCell::default(),
            busy: Cell::new(false),
            reading: Cell::new(false),
            said: RefCell::new(Said::Nothing),
            follows: RefCell::default(),
        }))
    }

    /// Read what is in use, unless a read or a change is under way.
    pub fn load(&self) {
        let inner = &self.0;
        if inner.reading.get() || inner.busy.get() {
            return;
        }
        let Some(program) = (inner.find)() else {
            inner.shown.replace(None);
            self.say(Said::Missing);
            return;
        };
        inner.reading.set(true);
        let first = inner.defaults.borrow().is_empty();
        let style = self.downgrade();
        spawn_blocking_result(
            move || {
                let defaults = first
                    .then(|| values(&run(&program, &["current", "--defaults", "--json"], None)?));
                (current(&program), defaults)
            },
            move |(read, defaults)| {
                let Some(style) = style.upgrade() else {
                    return;
                };
                style.0.reading.set(false);
                match defaults {
                    Some(Ok(defaults)) => {
                        style.0.defaults.replace(defaults);
                    }
                    Some(Err(error)) => log::warn!("BigStyle's defaults were not read: {error}"),
                    None => {}
                }
                // A change made meanwhile reads again when it ends.
                if !style.0.busy.get() {
                    style.take(read);
                }
            },
        );
    }

    /// Read again whenever the window `widget` is in comes back to the front:
    /// another program may have changed what the page shows.
    pub fn load_when_active(&self, widget: &impl IsA<gtk::Widget>) {
        let watched: Rc<RefCell<Option<Watched>>> = Rc::default();
        let (style, watch) = (self.downgrade(), Rc::clone(&watched));
        widget.connect_realize(move |widget| {
            let Some(window) = widget.root().and_downcast::<gtk::Window>() else {
                return;
            };
            let style = style.clone();
            let handler = window.connect_is_active_notify(move |window| {
                if window.is_active()
                    && let Some(style) = style.upgrade()
                {
                    style.load();
                }
            });
            watch.replace(Some((window.downgrade(), handler)));
        });
        widget.connect_unrealize(move |_| {
            if let Some((window, handler)) = watched.take()
                && let Some(window) = window.upgrade()
            {
                window.disconnect(handler);
            }
        });
    }

    /// The value of `key`, as `bigstyle set` spells it; `None` before BigStyle
    /// answered and for a key it does not print here.
    #[must_use]
    pub fn value(&self, key: &str) -> Option<String> {
        self.0.shown.borrow().as_ref()?.get(key).cloned()
    }

    /// Whether BigStyle said what is in use.
    #[must_use]
    pub fn answered(&self) -> bool {
        self.0.shown.borrow().is_some()
    }

    pub(crate) fn missing(&self) -> bool {
        *self.0.said.borrow() == Said::Missing
    }

    pub(crate) fn said(&self) -> Said {
        self.0.said.borrow().clone()
    }

    /// Whether any of `keys` is away from the value a new desktop starts with.
    pub(crate) fn changed(&self, keys: &[&str]) -> bool {
        !self.restoring(keys).is_empty()
    }

    /// Put `keys` back to the values a new desktop starts with.
    pub(crate) fn restore(&self, keys: &[&str]) {
        self.change(self.restoring(keys));
    }

    /// Put every setting back to what a new desktop starts with, in the theme
    /// BigStyle comes with for the scheme in use. The outline's line and the
    /// shadows are the compositor's, on no page here, and stay.
    pub fn restore_all(&self) {
        let compositors = |key: &str| {
            ["outline_width", "outline_glow", "shadow_", "menu_shadow_"]
                .iter()
                .any(|start| key.starts_with(start))
        };
        let keys: Vec<String> = self
            .0
            .defaults
            .borrow()
            .keys()
            .filter(|key| !compositors(key))
            .cloned()
            .collect();
        let mut changes = self.restoring(&keys.iter().map(String::as_str).collect::<Vec<_>>());
        let dark = self.value("mode").as_deref() == Some("dark");
        if let Some(first) = self.themes().iter().find(|theme| theme.dark == dark)
            && self.value("theme").as_ref() != Some(&first.name)
        {
            changes.insert("theme".to_owned(), first.name.clone());
        }
        self.change(changes);
    }

    fn restoring(&self, keys: &[&str]) -> Values {
        let shown = self.0.shown.borrow();
        let Some(shown) = shown.as_ref() else {
            return Values::new();
        };
        let defaults = self.0.defaults.borrow();
        keys.iter()
            .filter_map(|key| defaults.get_key_value(*key))
            .filter(|(key, value)| shown.get(*key).is_some_and(|now| now != *value))
            .map(|(key, value)| (key.clone(), value.clone()))
            .collect()
    }

    /// Use `value` for `key`, unless it is in use already.
    pub fn set(&self, key: &str, value: impl Into<String>) {
        let value = value.into();
        if self.value(key).as_ref() != Some(&value) {
            self.change(Values::from([(key.to_owned(), value)]));
        }
    }

    /// Use every value of `values` in one change.
    pub(crate) fn set_all(&self, values: &[(&str, &str)]) {
        self.change(
            values
                .iter()
                .map(|(key, value)| ((*key).to_owned(), (*value).to_owned()))
                .collect(),
        );
    }

    fn change(&self, changes: Values) {
        // Nothing to lay a change over: the page says why.
        if changes.is_empty() || !self.answered() {
            return;
        }
        if let Some(shown) = self.0.shown.borrow_mut().as_mut() {
            shown.extend(changes.clone());
        }
        self.0.queued.borrow_mut().extend(changes);
        self.follow_all();
        self.send();
    }

    /// Hand what waits to BigStyle in one call, unless one is already running.
    fn send(&self) {
        let inner = &self.0;
        if inner.busy.get() || inner.queued.borrow().is_empty() {
            return;
        }
        let Some(program) = (inner.find)() else {
            inner.queued.borrow_mut().clear();
            self.load();
            return;
        };
        let changes = inner.queued.take();
        inner.busy.set(true);
        // Held until the answer: closing the window does not lose a change
        // that waits behind this one.
        let style = self.clone();
        spawn_blocking_result(
            move || {
                let args: Vec<String> = std::iter::once("set".to_owned())
                    .chain(changes.iter().map(|(key, value)| format!("{key}={value}")))
                    .collect();
                (run(&program, &args, None), current(&program))
            },
            move |(set, read)| {
                style.0.busy.set(false);
                let refused = set.err().map(|error| {
                    log::warn!("BigStyle did not make a change: {error}");
                    Said::Refused(error.to_string())
                });
                if style.0.queued.borrow().is_empty() {
                    style.take(read);
                } else {
                    style.send();
                }
                if let Some(refused) = refused {
                    style.say(refused);
                } else if matches!(style.said(), Said::Refused(_)) {
                    style.say(Said::Nothing);
                }
            },
        );
    }

    /// Show what a read found.
    fn take(&self, read: Result<Values, Failure>) {
        match read {
            Ok(settings) => {
                self.0.shown.replace(Some(settings));
                if matches!(self.said(), Said::Missing | Said::Unread(_)) {
                    self.0.said.replace(Said::Nothing);
                }
                self.follow_all();
                self.list_themes();
            }
            Err(error) => {
                log::warn!("BigStyle did not say what is in use: {error}");
                self.0.shown.replace(None);
                self.say(Said::Unread(error.to_string()));
            }
        }
    }

    pub(crate) fn say(&self, said: Said) {
        self.0.said.replace(said);
        self.follow_all();
    }

    /// Call `draw` with `widget` now and after each change, while it lives.
    ///
    /// `draw` sets controls to what [`Self::value`] says; their handlers call
    /// [`Self::set`], which ignores a value already in use.
    pub fn follow<W: IsA<gtk::Widget>>(&self, widget: &W, draw: impl Fn(&W, &Self) + 'static) {
        draw(widget, self);
        let (widget, style) = (widget.downgrade(), self.downgrade());
        self.0.follows.borrow_mut().push(Rc::new(move || {
            let (Some(widget), Some(style)) = (widget.upgrade(), style.upgrade()) else {
                return false;
            };
            draw(&widget, &style);
            true
        }));
    }

    /// Draw every follower again: after a change of the program's own, which
    /// BigStyle knows nothing of.
    pub fn follow_all(&self) {
        // Out of the borrow: a follower can build widgets that follow too.
        let follows = self.0.follows.borrow().clone();
        let gone: Vec<Follow> = follows.into_iter().filter(|follow| !follow()).collect();
        if !gone.is_empty() {
            self.0
                .follows
                .borrow_mut()
                .retain(|follow| !gone.iter().any(|gone| Rc::ptr_eq(gone, follow)));
        }
    }

    /// Every theme, empty until BigStyle listed them; followers are called then.
    #[must_use]
    pub fn themes(&self) -> Rc<[Theme]> {
        if !self.0.themes_wanted.replace(true) && self.answered() {
            self.list_themes();
        }
        Rc::clone(&self.0.themes.borrow())
    }

    /// The theme in use, once the themes are listed.
    #[must_use]
    pub fn theme(&self) -> Option<Theme> {
        let name = self.value("theme")?;
        self.themes()
            .iter()
            .find(|theme| theme.name == name)
            .cloned()
    }

    /// The theme in use in its light or its dark version.
    #[must_use]
    pub fn theme_in(&self, dark: bool) -> Option<Theme> {
        let theme = self.theme()?;
        if theme.dark == dark {
            return Some(theme);
        }
        let themes = self.themes();
        let named = |name: &str| themes.iter().find(|other| other.name == name).cloned();
        // One of the person's own moves to the first theme of the other scheme.
        theme
            .sibling
            .as_deref()
            .and_then(named)
            .or_else(|| themes.iter().find(|other| other.dark == dark).cloned())
    }

    /// List the themes again when a page shows them and their colors as worn,
    /// or the themes themselves, are other than when last listed.
    fn list_themes(&self) {
        if !self.0.themes_wanted.get() {
            return;
        }
        let listed_for = [
            "accent",
            "accent_color",
            "light_intensity",
            "dark_intensity",
        ]
        .map(|key| self.value(key).unwrap_or_default())
        .join("\n");
        let listed = self.0.themes_for.borrow().as_ref() == Some(&listed_for);
        let known = self.value("theme").is_none_or(|name| {
            self.0
                .themes
                .borrow()
                .iter()
                .any(|theme| theme.name == name)
        });
        if listed && known {
            return;
        }
        let Some(program) = (self.0.find)() else {
            return;
        };
        self.0.themes_for.replace(Some(listed_for));
        let question = self.0.themes_asked.ask();
        let style = self.downgrade();
        spawn_blocking_result(
            move || themes(&run(&program, &["themes", "--json"], None)?),
            move |listed| {
                let Some(style) = style.upgrade() else {
                    return;
                };
                if !style.0.themes_asked.is(question) {
                    return;
                }
                match listed {
                    Ok(listed) => {
                        style.0.themes.replace(listed.into());
                        style.follow_all();
                    }
                    Err(error) => {
                        log::warn!("BigStyle did not list the themes: {error}");
                        // The next read lists them again.
                        style.0.themes_for.replace(None);
                    }
                }
            },
        );
    }

    /// Run a command that is not a setting, off the main loop, and give its
    /// answer to `done`.
    pub fn call(
        &self,
        args: Vec<String>,
        input: Option<String>,
        done: impl FnOnce(Result<String, Failure>) + 'static,
    ) {
        let Some(program) = (self.0.find)() else {
            done(Err(Failure::Missing));
            return;
        };
        spawn_blocking_result(move || run(&program, &args, input), done);
    }

    /// The themes changed on disk: list them again.
    pub(crate) fn themes_changed(&self) {
        self.0.themes_for.replace(None);
        self.list_themes();
    }

    fn downgrade(&self) -> WeakStyle {
        WeakStyle(Rc::downgrade(&self.0))
    }
}

#[derive(Clone)]
struct WeakStyle(std::rc::Weak<Inner>);

impl WeakStyle {
    fn upgrade(&self) -> Option<Style> {
        self.0.upgrade().map(Style)
    }
}

fn current(program: &std::path::Path) -> Result<Values, Failure> {
    values(&run(program, &["current", "--json"], None)?)
}

/// The settings `current --json` printed.
fn values(printed: &str) -> Result<Values, Failure> {
    let printed: BTreeMap<String, Value> =
        serde_json::from_str(printed).map_err(|error| Failure::Printed(error.to_string()))?;
    Ok(printed
        .into_iter()
        .map(|(key, value)| match value {
            Value::String(text) => (key, text),
            other => (key, other.to_string()),
        })
        .collect())
}

/// The themes `themes --json` printed.
fn themes(printed: &str) -> Result<Vec<Theme>, Failure> {
    let printed: Vec<Value> =
        serde_json::from_str(printed).map_err(|error| Failure::Printed(error.to_string()))?;
    printed
        .iter()
        .map(|entry| theme(entry).ok_or_else(|| Failure::Printed(entry["name"].to_string())))
        .collect()
}

fn theme(entry: &Value) -> Option<Theme> {
    let text = |key: &str| entry[key].as_str().map(str::to_owned);
    Some(Theme {
        name: text("name")?,
        dark: text("mode")? == "dark",
        builtin: entry["builtin"].as_bool()?,
        sibling: text("sibling"),
        scheme: text("scheme"),
        worn: entry["worn"]
            .as_object()?
            .iter()
            .filter_map(|(role, color)| Some((role.clone(), color.as_str()?.to_owned())))
            .collect(),
        terminal: entry["terminal"]
            .as_array()?
            .iter()
            .filter_map(|color| color.as_str().map(str::to_owned))
            .collect(),
    })
}

#[cfg(test)]
#[path = "style_tests.rs"]
mod tests;
