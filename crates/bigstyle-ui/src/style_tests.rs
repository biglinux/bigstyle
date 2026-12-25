// SPDX-License-Identifier: GPL-3.0-or-later
//! The pages over a stand-in for the `bigstyle` command, which answers from
//! files and writes down what it was asked.

use std::fs;
use std::os::unix::fs::PermissionsExt;
use std::path::PathBuf;

use adw::prelude::{AdwDialogExt, AdwWindowExt};
use big_testkit::harness::{pump_until, require_gtk_test};

use super::*;

const CURRENT: &str = r##"{"theme": "Nord", "mode": "dark", "accent": "theme",
"accent_color": "#8cc4d4", "light_intensity": "normal", "dark_intensity": "normal",
"style": "flat", "layout": "integrated", "corners": "round", "window_buttons": "circle",
"window_button_size": "normal", "transparency_window": 0, "transparency_headerbar": 0,
"transparency_sidebar": 0, "transparency_menus": 0, "text_points": 10.3, "font": "Sans",
"document_fonts": false, "monospace_font": "Monospace", "monospace_points": 10,
"smoothing": true, "hinting": "slight", "subpixel": "none", "font_dpi": "screen",
"icons": "breeze", "flatpak": true}"##;
const DEFAULTS: &str = r#"{"style": "flat", "corners": "round", "text_points": 10,
"accent": "theme", "flatpak": true}"#;
const THEMES: &str = r##"[
{"name": "Snow", "mode": "light", "builtin": true, "sibling": "Nord", "scheme": "snow",
 "colors": {}, "worn": {"window_bg_color": "#ffffff"}, "terminal": []},
{"name": "Nord", "mode": "dark", "builtin": true, "sibling": "Snow", "scheme": "nord",
 "colors": {}, "worn": {"window_bg_color": "#2e3440"}, "terminal": []},
{"name": "Mine", "mode": "light", "builtin": false, "sibling": null, "scheme": "user-mine",
 "colors": {}, "worn": {"window_bg_color": "#eeeeee"}, "terminal": []}]"##;

/// A folder with the stand-in, removed with it. The theme list in `held` is
/// printed once, late, before any other. A command answers late while
/// `COMMAND-late` is there, `current` once, and warns what `COMMAND-warning` holds.
struct Fake(PathBuf);

impl Fake {
    fn new(name: &str) -> Self {
        let folder =
            std::env::temp_dir().join(format!("bigstyle-ui-{name}-{}", std::process::id()));
        fs::create_dir_all(&folder).expect("a folder for the stand-in");
        let fake = Self(folder);
        fake.answer("current", CURRENT);
        fake.answer("defaults", DEFAULTS);
        fake.answer("themes", THEMES);
        let at = fake.0.display();
        let script = format!(
            "#!/bin/sh\ncase \"$1 $2\" in\n'current --defaults') cat '{at}/defaults' ;;\n\
             current*) [ ! -e '{at}/warning' ] || cat '{at}/warning' >&2\n\
             said=$(cat '{at}/current'); if rm '{at}/current-late' 2>/dev/null; then sleep 0.5; fi\n\
             printf '%s' \"$said\" ;;\nthemes*) if mv '{at}/held' '{at}/taken' 2>/dev/null; then sleep 0.5\n\
             cat '{at}/taken'; else cat '{at}/themes'; fi ;;\n\
             *) printf '%s\\n' \"$*\" >>'{at}/asked'\n\
             [ ! -e '{at}/refusal' ] || {{ cat '{at}/refusal' >&2; exit 2; }}\n\
             [ ! -e \"{at}/$1-late\" ] || sleep 0.5\n\
             [ ! -e \"{at}/$1-warning\" ] || cat \"{at}/$1-warning\" >&2\n\
             [ ! -e \"{at}/$1\" ] || cat \"{at}/$1\" ;;\nesac\n"
        );
        let program = fake.0.join("bigstyle");
        fs::write(&program, script).expect("the stand-in");
        fs::set_permissions(&program, fs::Permissions::from_mode(0o755)).expect("runnable");
        fake
    }

    fn answer(&self, what: &str, printed: &str) {
        fs::write(self.0.join(what), printed).expect("an answer");
    }

    fn asked(&self) -> Vec<String> {
        fs::read_to_string(self.0.join("asked"))
            .unwrap_or_default()
            .lines()
            .map(str::to_owned)
            .collect()
    }

    fn style(&self) -> Style {
        let program = self.0.join("bigstyle");
        let style = Style::new(move || Some(program.clone()));
        style.load();
        assert!(pump_until(|| style.answered()), "BigStyle did not answer");
        style
    }
}

impl Drop for Fake {
    fn drop(&mut self) {
        if let Err(error) = fs::remove_dir_all(&self.0) {
            eprintln!("{} was left: {error}", self.0.display());
        }
    }
}

fn start() {
    adw::init().expect("libadwaita");
    crate::init();
}

/// The radio named `name` under `widget`.
fn radio(widget: &gtk::Widget, name: &str) -> Option<gtk::CheckButton> {
    if let Some(button) = widget.downcast_ref::<gtk::CheckButton>()
        && has_text(widget, name)
    {
        return Some(button.clone());
    }
    let mut child = widget.first_child();
    while let Some(widget) = child {
        if let Some(found) = radio(&widget, name) {
            return Some(found);
        }
        child = widget.next_sibling();
    }
    None
}

fn has_text(widget: &gtk::Widget, text: &str) -> bool {
    if let Some(label) = widget.downcast_ref::<gtk::Label>() {
        return label.label() == text;
    }
    let mut child = widget.first_child();
    while let Some(widget) = child {
        if has_text(&widget, text) {
            return true;
        }
        child = widget.next_sibling();
    }
    false
}

#[test]
fn values_spelled_as_set_takes_them() {
    let values = values(CURRENT).expect("the documented shape");
    let spelled = |key: &str| values[key].as_str();
    assert_eq!(spelled("theme"), "Nord");
    assert_eq!(spelled("text_points"), "10.3");
    assert_eq!(spelled("monospace_points"), "10");
    assert_eq!(spelled("flatpak"), "true");
    assert!(matches!(super::values("[]"), Err(Failure::Printed(_))));
    assert!(matches!(themes("[{}]"), Err(Failure::Printed(_))));
}

/// Showing what is in use asks for nothing; a choice asks for that one key.
#[test]
#[ignore = "display: needs a GTK display"]
fn choice_asks_for_one_key() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("choice");
        let style = fake.style();
        let groups: Vec<_> = crate::colors::page(&style, None)
            .into_iter()
            .chain(crate::finish::page(&style, true))
            .chain(crate::text::page(&style))
            .collect();
        let find = |name: &str| {
            groups
                .iter()
                .find_map(|group| radio(group.upcast_ref(), name))
        };
        assert!(pump_until(|| find("Nord").is_some()), "no theme listed");
        assert!(find("Nord").is_some_and(|theme| theme.is_active()));
        assert!(find("Snow").is_none(), "a light theme among the dark ones");
        assert!(find("Mine").is_some(), "the person's theme is always there");
        assert!(fake.asked().is_empty(), "{:?}", fake.asked());

        find(&crate::tr("Glazed"))
            .expect("the finish")
            .set_active(true);
        assert!(pump_until(|| !fake.asked().is_empty()));
        assert_eq!(fake.asked(), ["set style=glazed"]);
        // The stand-in still says flat, and that is what the page goes back to.
        assert!(pump_until(
            || find(&crate::tr("Flat")).is_some_and(|flat| flat.is_active())
        ));
        assert_eq!(fake.asked().len(), 1);
    });
}

/// Changes made while one is on its way go together, the last of each key.
#[test]
#[ignore = "display: needs a GTK display"]
fn waiting_changes_go_together() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("queue");
        let style = fake.style();
        style.set("corners", "soft");
        style.set("text_points", "12");
        style.set("text_points", "14");
        style.set("style", "soft");
        assert!(pump_until(|| fake.asked().len() == 2));
        assert_eq!(
            fake.asked(),
            ["set corners=soft", "set style=soft text_points=14"]
        );
    });
}

/// Another program can raise the window and a bar at once: the slider follows
/// without asking BigStyle for its old limit.
#[test]
#[ignore = "display: needs a GTK display"]
fn bars_rise_with_the_window() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("rise");
        let style = fake.style();
        let page = gtk::Box::new(gtk::Orientation::Vertical, 0);
        for group in crate::finish::page(&style, true) {
            page.append(&group);
        }
        let raised = CURRENT
            .replace(
                r#""transparency_window": 0"#,
                r#""transparency_window": 20"#,
            )
            .replace(
                r#""transparency_sidebar": 0"#,
                r#""transparency_sidebar": 15"#,
            );
        fake.answer("current", &raised);
        style.load();
        assert!(pump_until(|| has_text(page.upcast_ref(), "20%")));
        assert!(has_text(page.upcast_ref(), "15%"), "the sidebar stayed");
        assert!(fake.asked().is_empty(), "{:?}", fake.asked());
    });
}

/// Themes that could not be listed in a new accent are listed at the next read.
#[test]
#[ignore = "display: needs a GTK display"]
fn failed_theme_list_asked_again() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("retry");
        let style = fake.style();
        assert!(pump_until(|| style.themes().len() == 3));
        fake.answer("held", "[");
        fake.answer("themes", &THEMES.replace("#2e3440", "#101010"));
        fake.answer("current", &CURRENT.replace("#8cc4d4", "#ff0000"));
        style.load();
        assert!(pump_until(|| fake.0.join("taken").exists()));
        assert!(pump_until(|| {
            style.load();
            style.themes()[1].worn["window_bg_color"] == "#101010"
        }));
    });
}

/// The answer to the last question stands when an older one comes after it.
#[test]
#[ignore = "display: needs a GTK display"]
fn late_theme_list_is_dropped() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("late");
        fake.answer("held", "[]");
        let style = fake.style();
        assert!(style.themes().is_empty());
        assert!(pump_until(|| fake.0.join("taken").exists()));
        style.themes_changed();
        assert!(pump_until(|| style.themes().len() == 3));
        let late = std::time::Instant::now() + std::time::Duration::from_secs(1);
        assert!(pump_until(|| std::time::Instant::now() > late));
        assert_eq!(style.themes().len(), 3);
    });
}

/// The icon page fills itself once BigStyle answers after a failure.
#[test]
#[ignore = "display: needs a GTK display"]
fn failed_icon_list_asked_again() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("icons");
        fake.answer("refusal", "bigstyle: error: busy\n");
        fake.answer("icon-sets", r#"[{"name": "breeze", "label": "Breeze"}]"#);
        let style = fake.style();
        let window = gtk::Window::new();
        window.set_child(crate::icons::page(&style).first());
        window.present();
        assert!(pump_until(|| fake.asked().len() == 1));
        fs::remove_file(fake.0.join("refusal")).expect("the refusal");
        assert!(pump_until(|| {
            style.load();
            radio(window.upcast_ref(), "Breeze").is_some()
        }));
        assert_eq!(fake.asked(), ["icon-sets --json"; 2]);
        window.destroy();
    });
}

/// A theme named like an option is still a name.
#[test]
#[ignore = "display: needs a GTK display"]
fn hyphen_names_stay_names() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("hyphen");
        let style = fake.style();
        let theme = Theme {
            name: "-mine".to_owned(),
            ..themes(THEMES).expect("the documented shape").remove(2)
        };
        crate::editor::edit(
            gtk::Label::new(None).upcast_ref(),
            &style,
            &theme,
            |_, _| {},
        );
        assert!(pump_until(|| fake.asked().len() == 1));
        crate::editor::save(&style, "{}".to_owned(), Some("-mine"), |_| {});
        assert!(pump_until(|| fake.asked().len() == 2));
        assert_eq!(
            fake.asked(),
            ["show-theme -- -mine", "save-theme - --replace=-mine"]
        );
    });
}

#[test]
#[ignore = "display: needs a GTK display"]
fn active_window_reads_bigstyle() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("active");
        let program = fake.0.join("bigstyle");
        let style = Style::new(move || Some(program.clone()));
        let window = gtk::Window::new();
        style.load_when_active(&window);
        window.present();
        assert!(pump_until(|| style.answered()));
        window.destroy();
    });
}

/// A theme brings its own scheme, so light chosen just before it says nothing more.
#[test]
#[ignore = "display: needs a GTK display"]
fn theme_wins_over_an_earlier_mode() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("mode");
        let style = fake.style();
        style.set("corners", "soft");
        style.set("mode", "light");
        style.set("theme", "Mine");
        assert!(pump_until(|| fake.asked().len() == 2));
        assert_eq!(fake.asked(), ["set corners=soft", "set theme=Mine"]);
    });
}

/// A moving slider hands over the value it rests at, and any other choice takes
/// it along at once.
#[test]
#[ignore = "display: needs a GTK display"]
fn slider_waits_until_it_rests() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("rest");
        let style = fake.style();
        for percent in 1..=5 {
            style.set_at_rest("transparency_menus", percent.to_string());
        }
        style.load();
        assert_eq!(style.value("transparency_menus").as_deref(), Some("5"));
        assert!(pump_until(|| !fake.asked().is_empty()));
        assert_eq!(fake.asked(), ["set transparency_menus=5"]);
        assert!(pump_until(|| !style.changing()));
        style.set_at_rest("transparency_menus", "7");
        style.set("corners", "soft");
        assert!(pump_until(|| fake.asked().len() == 2));
        assert_eq!(fake.asked()[1], "set corners=soft transparency_menus=7");
    });
}

/// The program ends once the changes behind the running one are written.
#[test]
#[ignore = "display: needs a GTK display"]
fn changes_outlive_the_window() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("close");
        let style = fake.style();
        let app = gtk::Application::builder()
            .flags(gio::ApplicationFlags::NON_UNIQUE)
            .build();
        app.set_default();
        app.connect_activate(move |app| {
            let window = gtk::ApplicationWindow::new(app);
            window.present();
            style.set("corners", "soft");
            style.set("style", "soft");
            style.call(vec!["save-theme".to_owned()], None, {
                let style = style.clone();
                move |_| style.set("theme", "Mine")
            });
            window.close();
        });
        app.run_with_args::<&str>(&[]);
        let asked = fake.asked();
        assert!(
            asked.iter().any(|call| call.contains("style=soft")),
            "{asked:?}"
        );
        assert!(
            asked.iter().any(|call| call.contains("theme=Mine")),
            "{asked:?}"
        );
    });
}

/// A change made behind it does not take the words of the one before.
#[test]
#[ignore = "display: needs a GTK display"]
fn warning_stays_behind_another_change() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("behind");
        let words = "font stays as it is: not installed";
        fake.answer("reset-warning", &format!("bigstyle: warning: {words}\n"));
        let style = fake.style();
        let status = crate::status_group(&style, None);
        style.restore_all();
        style.set("corners", "soft");
        assert!(pump_until(|| fake.asked().len() == 2 && status.is_visible()));
        assert_eq!(fake.asked(), ["reset", "set corners=soft"]);
        assert!(has_text(status.upcast_ref(), words));
    });
}

/// What was read before a change says nothing over what was read after it.
#[test]
#[ignore = "display: needs a GTK display"]
fn older_read_is_dropped() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("older");
        let style = fake.style();
        let late = fake.0.join("current-late");
        fs::write(&late, "").expect("written");
        style.load();
        assert!(pump_until(|| !late.exists()));
        fake.answer("current", &CURRENT.replace("round", "soft"));
        style.set("corners", "soft");
        assert!(pump_until(|| !style.changing()));
        let after = std::time::Instant::now() + std::time::Duration::from_secs(1);
        assert!(pump_until(|| std::time::Instant::now() > after));
        assert_eq!(style.value("corners").as_deref(), Some("soft"));
    });
}

/// Unsmoothed letters are drawn one way, whatever hinting is kept beside it.
#[test]
#[ignore = "display: needs a GTK display"]
fn unsmoothed_letters_are_marked() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("unsmoothed");
        let plain = CURRENT.replace(r#""smoothing": true"#, r#""smoothing": false"#);
        fake.answer("current", &plain);
        let style = fake.style();
        let page = gtk::Box::new(gtk::Orientation::Vertical, 0);
        for group in crate::text::page(&style) {
            page.append(&group);
        }
        assert!(
            radio(page.upcast_ref(), &crate::tr("Unsmoothed")).is_some_and(|tile| tile.is_active())
        );
    });
}

/// A click on the one theme there is does not take its mark away.
#[test]
#[ignore = "display: needs a GTK display"]
fn only_choice_stays_marked() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("only");
        let style = fake.style();
        let gallery = crate::gallery::themes(
            &style,
            "Yours",
            |_, theme| !theme.builtin,
            |_, _| true,
            |_, _| panic!("it is in use already"),
        );
        assert!(pump_until(|| radio(&gallery, "Mine").is_some()));
        let mine = radio(&gallery, "Mine").expect("shown");
        assert!(mine.is_active());
        mine.activate();
        assert!(mine.is_active());
    });
}

/// Saving waits for the accent, which leaves a color chosen after it; while the
/// theme is saved nothing changes.
#[test]
#[ignore = "display: needs a GTK display"]
fn editor_saves_what_it_shows() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("editor");
        let document = |accent: &str| {
            format!(
                r#"{{"name": "Mine", "variant": "light", "colors": {{"accent_color": "{accent}",
                "accent_bg_color": "{accent}"}}}}"#
            )
        };
        fake.answer("show-theme", &document("#111111"));
        let style = fake.style();
        let theme = themes(THEMES).expect("the documented shape").remove(2);
        let window = adw::Window::new();
        let page = gtk::Label::new(None);
        window.set_content(Some(&page));
        window.present();
        crate::editor::edit(page.upcast_ref(), &style, &theme, |_, _| {});
        assert!(pump_until(|| window.visible_dialog().is_some()));
        let shown = subtree(window.visible_dialog().expect("the editor").upcast_ref());
        let button = shown
            .iter()
            .filter_map(|widget| widget.downcast_ref::<gtk::Button>())
            .find(|button| button.label().as_deref() == Some(crate::tr("Save").as_str()))
            .expect("the button");
        let colors: Vec<_> = shown
            .iter()
            .filter_map(|widget| widget.downcast_ref::<gtk::ColorDialogButton>())
            .collect();
        let [chosen, text, background] = colors[..3] else {
            panic!("the accent, and its roles");
        };
        let color = |name: &str| gtk::gdk::RGBA::parse(name).expect("a color");

        fake.answer("show-theme", &document("#222222"));
        fake.answer("show-theme-late", "");
        chosen.set_rgba(&color("#333333"));
        assert!(!button.is_sensitive());
        background.set_rgba(&color("#444444"));
        assert!(pump_until(|| button.is_sensitive()));
        assert_eq!(text.rgba(), color("#222222"));
        assert_eq!(background.rgba(), color("#444444"));

        fake.answer("save-theme", r#"{"name": "Mine", "scheme": "user-mine"}"#);
        fake.answer("save-theme-late", "");
        button.emit_clicked();
        assert!(!text.is_sensitive());
        window.visible_dialog().expect("the editor").close();
        assert!(window.visible_dialog().is_some());
        assert!(pump_until(|| window.visible_dialog().is_none()));
        window.destroy();
    });
}

/// What a call that worked left out is said, until nothing is.
#[test]
#[ignore = "display: needs a GTK display"]
fn warnings_are_shown() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("warning");
        fake.answer(
            "warning",
            "Gtk-WARNING: noise\nbigstyle: warning: your themes could not be read: broken\n",
        );
        let style = fake.style();
        let status = crate::status_group(&style, None);
        assert!(status.is_visible());
        assert!(has_text(
            status.upcast_ref(),
            "your themes could not be read: broken"
        ));
        fs::remove_file(fake.0.join("warning")).expect("the warning");
        style.load();
        assert!(pump_until(|| !status.is_visible()));
    });
}

#[test]
#[ignore = "display: needs a GTK display"]
fn refused_flatpak_paths_are_named() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("flatpak");
        let refused = r#""flatpak": false, "flatpak_refused": "xdg-config/gtk-4.0", "flatpak_grantable": false"#;
        fake.answer("current", &CURRENT.replace(r#""flatpak": true"#, refused));
        let style = fake.style();
        let page = gtk::Box::new(gtk::Orientation::Vertical, 0);
        for group in crate::colors::page(&style, None) {
            page.append(&group);
        }
        let words = crate::tr("Your Flatpak permissions keep apps from reading {paths}")
            .replace("{paths}", "xdg-config/gtk-4.0");
        let label = subtree(page.upcast_ref())
            .into_iter()
            .find(|widget| {
                widget
                    .downcast_ref::<gtk::Label>()
                    .is_some_and(|label| label.label() == words)
            })
            .expect("the paths");
        assert!(!label.is_sensitive());
    });
}

/// `widget` and everything under it.
fn subtree(widget: &gtk::Widget) -> Vec<gtk::Widget> {
    let mut found = vec![widget.clone()];
    let mut child = widget.first_child();
    while let Some(widget) = child {
        found.extend(subtree(&widget));
        child = widget.next_sibling();
    }
    found
}

/// Restore puts back only what differs, and offers itself only then.
#[test]
#[ignore = "display: needs a GTK display"]
fn restore_covers_what_differs() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("restore");
        let style = fake.style();
        assert!(pump_until(|| style.changed(&["text_points"])));
        assert!(!style.changed(&["style", "corners"]));
        // A key without a default is never offered.
        assert!(!style.changed(&["icons"]));
        style.restore(&["style", "text_points", "icons"]);
        assert!(pump_until(|| !fake.asked().is_empty()));
        assert_eq!(fake.asked(), ["reset text_points"]);
        style.restore_all();
        assert!(pump_until(|| fake.asked().len() == 2));
        assert_eq!(fake.asked()[1], "reset");
    });
}

/// A refusal is said in BigStyle's words until a change goes through.
#[test]
#[ignore = "display: needs a GTK display"]
fn refusal_said_until_a_change_works() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("refusal");
        let style = fake.style();
        fake.answer("refusal", "bigstyle: error: icons: not installed\n");
        style.set("icons", "Gone");
        assert!(pump_until(|| {
            style.said() == Said::Refused("icons: not installed".to_owned())
        }));
        fs::remove_file(fake.0.join("refusal")).expect("the refusal");
        style.set("style", "soft");
        assert!(pump_until(|| style.said() == Said::Nothing));
    });
}

/// Without BigStyle the page says so, and nothing pretends to answer.
#[test]
#[ignore = "display: needs a GTK display"]
fn missing_bigstyle_is_said() {
    require_gtk_test(|| {
        start();
        let style = Style::new(|| None);
        let status = crate::status_group(&style, None);
        let groups = crate::colors::page(&style, None);
        style.load();
        assert!(status.is_visible());
        assert!(groups.iter().all(|group| !group.is_visible()));
    });
}

/// A closed page is let go: its controls hold BigStyle, which holds them weakly.
#[test]
#[ignore = "display: needs a GTK display"]
fn closed_page_is_let_go() {
    require_gtk_test(|| {
        start();
        let fake = Fake::new("leak");
        let style = fake.style();
        let kept = style.downgrade();
        let groups: Vec<_> = crate::colors::page(&style, None)
            .into_iter()
            .chain(crate::finish::page(&style, true))
            .chain(crate::text::page(&style))
            .chain(crate::icons::page(&style))
            .chain([crate::status_group(&style, None)])
            .collect();
        assert!(pump_until(|| !style.themes().is_empty()));
        drop((style, groups));
        assert!(
            pump_until(|| kept.upgrade().is_none()),
            "a page keeps BigStyle alive"
        );
    });
}
