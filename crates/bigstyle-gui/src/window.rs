// SPDX-License-Identifier: GPL-3.0-or-later
//! The main window: the pages beside their list.

use std::cell::Cell;

use adw::prelude::*;
use big_gtk_kit::alert::Alert;
use big_gtk_kit::menu::append_shared_section;
use big_gtk_kit::{breakpoint, tooltip, window_handle};
use big_os_kit::compositor_session::on_big_compositor;
use bigstyle_ui::{Style, colors, command, finish, icons, status_group, text, tr};
use gtk::{gio, glib};

pub(crate) fn open(app: &adw::Application) {
    let style = Style::new(command::installed);
    let window = adw::ApplicationWindow::builder()
        .application(app)
        .title("BigStyle")
        .default_width(960)
        .default_height(680)
        .width_request(360)
        .height_request(420)
        .build();
    style.load_when_active(&window);
    follow_first_apply(&window, &style);

    let pages = gtk::Stack::new();
    let list = gtk::ListBox::builder()
        .css_classes(["navigation-sidebar"])
        .tab_behavior(gtk::ListTabBehavior::Item)
        .build();
    let mut titles = Vec::new();
    for (title, icon, groups) in [
        (
            tr("Colors and themes"),
            "preferences-desktop-appearance-symbolic",
            colors::page(&style, None),
        ),
        (
            tr("Windows and buttons"),
            "applications-graphics-symbolic",
            // big-compositor's blur is one of its own effects.
            finish::page(&style, !on_big_compositor()),
        ),
        (tr("Letters"), "font-x-generic-symbolic", text::page(&style)),
        (tr("Icons"), "view-grid-symbolic", icons::page(&style)),
    ] {
        pages.add_child(&super::page(
            std::iter::once(status_group(&style, None)).chain(groups),
        ));
        let line = gtk::Box::new(gtk::Orientation::Horizontal, 12);
        line.append(&gtk::Image::from_icon_name(icon));
        line.append(&gtk::Label::new(Some(&title)));
        let row = gtk::ListBoxRow::builder().child(&line).build();
        row.update_property(&[gtk::accessible::Property::Label(&title)]);
        list.append(&row);
        titles.push(title);
    }

    let content = adw::ToolbarView::builder().content(&pages).build();
    let bar = window_handle::header_bar(adw::HeaderBar::builder());
    let menu = gtk::MenuButton::builder()
        .icon_name("open-menu-symbolic")
        .menu_model(&main_menu())
        .primary(true)
        .build();
    tooltip::name_control(&menu, &tr("Main menu"));
    bar.pack_end(&menu);
    content.add_top_bar(&bar);
    let side = adw::ToolbarView::builder()
        .content(&gtk::ScrolledWindow::builder().child(&list).build())
        .build();
    side.add_top_bar(&window_handle::header_bar(adw::HeaderBar::builder()));
    let shown = adw::NavigationPage::new(&content, &titles[0]);
    let split = adw::NavigationSplitView::builder()
        .sidebar(&adw::NavigationPage::new(&side, "BigStyle"))
        .content(&shown)
        .build();
    {
        let split = split.downgrade();
        list.connect_row_selected(move |_, row| {
            let Some(index) = row.and_then(|row| usize::try_from(row.index()).ok()) else {
                return;
            };
            if let Some(page) = pages
                .pages()
                .item(index as u32)
                .and_downcast::<gtk::StackPage>()
            {
                pages.set_visible_child(&page.child());
            }
            shown.set_title(&titles[index]);
            if let Some(split) = split.upgrade() {
                split.set_show_content(true);
            }
        });
    }
    {
        // On a narrow window the row left behind stays selected: choosing it
        // again only activates it.
        let split = split.downgrade();
        list.connect_row_activated(move |_, _| {
            if let Some(split) = split.upgrade() {
                split.set_show_content(true);
            }
        });
    }
    list.select_row(list.row_at_index(0).as_ref());
    split.set_show_content(false);
    let narrow = adw::Breakpoint::new(adw::BreakpointCondition::new_length(
        adw::BreakpointConditionLengthType::MaxWidth,
        640.0,
        adw::LengthUnit::Sp,
    ));
    narrow.add_setter(&split, "collapsed", Some(&true.to_value()));
    breakpoint::add(&window, narrow);
    window.set_content(Some(&split));

    add_actions(&window, &style);
    for (action, keys, _) in shortcuts() {
        app.set_accels_for_action(action, &[keys]);
    }
    style.load();
    window.present();
}

fn main_menu() -> gio::Menu {
    let menu = gio::Menu::new();
    append_shared_section(&menu, None, "defaults", || {
        let section = gio::Menu::new();
        section.append(
            Some(&tr("Restore everything to the default…")),
            Some("win.restore"),
        );
        section
    });
    append_shared_section(&menu, None, "about", || {
        let section = gio::Menu::new();
        section.append(Some(&tr("Keyboard shortcuts")), Some("win.shortcuts"));
        section.append(Some(&tr("About BigStyle")), Some("win.about"));
        section
    });
    menu
}

fn add_actions(window: &adw::ApplicationWindow, style: &Style) {
    let restore = gio::ActionEntry::builder("restore")
        .activate({
            let style = style.clone();
            move |window: &adw::ApplicationWindow, _, _| ask_restore(window, &style)
        })
        .build();
    let about = gio::ActionEntry::builder("about")
        .activate(|window: &adw::ApplicationWindow, _, _| super::about(window))
        .build();
    let keys = gio::ActionEntry::builder("shortcuts")
        .activate(|window: &adw::ApplicationWindow, _, _| {
            // Kept: libadwaita does not free a shortcuts dialog.
            big_gtk_kit::dialog::present_kept(window, shortcuts_dialog);
        })
        .build();
    let themes = THEME_ACTIONS.map(|(name, run)| {
        let style = style.clone();
        gio::ActionEntry::builder(name)
            .activate(move |window: &adw::ApplicationWindow, _, _| run(window.upcast_ref(), &style))
            .build()
    });
    window.add_action_entries([restore, about, keys]);
    window.add_action_entries(themes);
    if let Some(edit) = window
        .lookup_action("edit")
        .and_downcast::<gio::SimpleAction>()
    {
        style.follow(window, move |_, style| {
            edit.set_enabled(colors::wears_own(style));
        });
    }
}

type OnTheme = fn(&gtk::Widget, &Style);

/// The rows of "Your themes" that a key reaches from any page.
const THEME_ACTIONS: [(&str, OnTheme); 4] = [
    ("edit", colors::edit_current),
    ("create", colors::create_from_current),
    ("import", colors::import),
    ("export", colors::export),
];

/// Every key of the window: its action, the key and what it does.
fn shortcuts() -> [(&'static str, &'static str, String); 7] {
    [
        ("win.edit", "<Control>e", tr("Edit your theme in use")),
        (
            "win.create",
            "<Control>n",
            tr("Create a theme from the current one"),
        ),
        ("win.import", "<Control>o", tr("Import a theme")),
        ("win.export", "<Control>s", tr("Export the current theme")),
        (
            "win.shortcuts",
            "<Control>question",
            tr("Keyboard shortcuts"),
        ),
        ("window.close", "<Control>w", tr("Close the window")),
        ("app.quit", "<Control>q", tr("Quit")),
    ]
}

fn shortcuts_dialog() -> adw::ShortcutsDialog {
    let section = adw::ShortcutsSection::new(None);
    for (_, keys, title) in shortcuts() {
        section.add(adw::ShortcutsItem::new(&title, keys));
    }
    let dialog = adw::ShortcutsDialog::new();
    dialog.add(section);
    dialog
}

fn ask_restore(window: &adw::ApplicationWindow, style: &Style) {
    let alert = Alert::new(
        Some(window),
        Some(&tr("Restore everything to the default?")),
        Some(&tr(
            "Colors, windows and letters go back to how BigStyle comes. Light or dark, the icon set and the themes you made stay.",
        )),
    );
    alert.add_responses(&[("cancel", &tr("Cancel")), ("restore", &tr("Restore"))]);
    alert
        .dialog()
        .set_response_appearance("restore", adw::ResponseAppearance::Destructive);
    alert.set_default_response(Some("cancel"));
    alert.dialog().set_close_response("cancel");
    let style = style.clone();
    alert.choose(move |answer| {
        if answer == "restore" {
            style.restore_all();
        }
    });
}

/// Wear the first theme applied: GTK reads `gtk.css` once as it starts, so one
/// that did not exist then reaches this window by hand.
fn follow_first_apply(window: &adw::ApplicationWindow, style: &Style) {
    let sheet = glib::user_config_dir().join("gtk-4.0/gtk.css");
    if sheet.exists() {
        return;
    }
    // Imported by its place, so what it imports beside it is found.
    let import = format!("@import url(\"{}\");", gio::File::for_path(&sheet).uri());
    let worn = Cell::new(false);
    style.follow(window, move |_, _| {
        if !worn.get() && sheet.exists() {
            big_gtk_kit::css::install(&import, gtk::STYLE_PROVIDER_PRIORITY_USER);
            worn.set(true);
        }
    });
}
