// SPDX-License-Identifier: GPL-3.0-or-later
//! BigStyle's window, and the small one a program opens to wear a palette of
//! its own.

mod program;
mod window;

use adw::prelude::*;
use bigstyle_ui::tr;
use gtk::{gio, glib};

fn main() -> glib::ExitCode {
    let app = adw::Application::builder()
        .application_id("com.biglinux.BigStyle")
        .build();
    let option = |name: &str, kind: glib::OptionArg, about: &str, value: Option<&str>| {
        app.add_main_option(
            name,
            glib::Char::from(0),
            glib::OptionFlags::NONE,
            kind,
            about,
            value,
        );
    };
    option(
        "app",
        glib::OptionArg::String,
        "Open only the palette choice of the program with this id",
        Some("ID"),
    );
    option(
        "app-name",
        glib::OptionArg::String,
        "The program's name for that window to show, its id when absent",
        Some("NAME"),
    );
    option(
        "new",
        glib::OptionArg::None,
        "Open the theme editor at once on a copy of what the program wears",
        None,
    );
    app.connect_handle_local_options(|_, options| {
        let text = |name: &str| options.lookup::<String>(name).ok().flatten();
        let Some(id) = text("app") else {
            if options.contains("app-name") || options.contains("new") {
                eprintln!("--app-name and --new need --app ID, the program to choose for.");
                return std::ops::ControlFlow::Break(glib::ExitCode::FAILURE);
            }
            return std::ops::ControlFlow::Continue(());
        };
        if !program::is_id(&id) {
            eprintln!("Not a program id: {id:?}");
            return std::ops::ControlFlow::Break(glib::ExitCode::FAILURE);
        }
        let name = text("app-name").unwrap_or_else(|| id.clone());
        std::ops::ControlFlow::Break(for_program(id, name, options.contains("new")))
    });
    app.connect_startup(|app| {
        start();
        shortcuts(app);
    });
    app.connect_activate(|app| match app.active_window() {
        Some(window) => window.present(),
        None => window::open(app),
    });
    app.run()
}

/// One program's palette, opened by that program: an instance of its own.
fn for_program(id: String, name: String, create: bool) -> glib::ExitCode {
    let app = adw::Application::builder()
        .application_id("com.biglinux.BigStyle.AppScheme")
        .flags(gio::ApplicationFlags::NON_UNIQUE)
        .build();
    app.connect_startup(|app| {
        start();
        shortcuts(app);
    });
    app.connect_activate(move |app| program::open(app, &id, &name, create));
    app.run_with_args::<&str>(&[])
}

fn start() {
    big_gtk_kit::install();
    bigstyle_ui::init();
    gtk::Window::set_default_icon_name("com.biglinux.BigStyle");
}

fn shortcuts(app: &adw::Application) {
    let quit = gio::ActionEntry::builder("quit")
        .activate(|app: &adw::Application, _, _| {
            // Each window's own close, so an editor asks about unsaved changes.
            for window in app.windows() {
                window.close();
            }
        })
        .build();
    app.add_action_entries([quit]);
    app.set_accels_for_action("app.quit", &["<Control>q"]);
    app.set_accels_for_action("window.close", &["<Control>w"]);
}

/// The groups of a page, scrolling in a column as wide as settings read.
fn page(groups: impl IntoIterator<Item = adw::PreferencesGroup>) -> adw::PreferencesPage {
    let page = adw::PreferencesPage::new();
    for group in groups {
        page.add(&group);
    }
    page
}

/// The window's words about BigStyle itself.
fn about(parent: &adw::ApplicationWindow) {
    let about = adw::AboutDialog::builder()
        .application_name("BigStyle")
        .application_icon("com.biglinux.BigStyle")
        .version(env!("CARGO_PKG_VERSION"))
        .developer_name("BigLinux")
        .website("https://github.com/biglinux/bigstyle")
        .issue_url("https://github.com/biglinux/bigstyle/issues")
        .license_type(gtk::License::Gpl30)
        .comments(tr("One appearance for GTK and Qt applications"))
        .build();
    about.present(Some(parent));
}
