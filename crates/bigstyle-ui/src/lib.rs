// SPDX-License-Identifier: GPL-3.0-or-later
//! BigStyle's settings pages, for any program that shows them: its own window
//! and BigDesktop's settings.
//!
//! Everything goes through the `bigstyle` command ([`Style`]): these pages keep
//! no copy of its rules, and work on any desktop where the command does. Each
//! page is a list of groups for an `AdwPreferencesPage` or a page like it.

#![warn(missing_docs)]

pub mod colors;
pub mod command;
pub mod editor;
pub mod finish;
mod font_files;
pub mod gallery;
pub mod icons;
mod picture;
mod rows;
mod style;
pub mod text;

pub use rows::status_group;
pub use style::{Style, Theme};

/// The catalog of these pages' words, installed with the `bigstyle` package.
pub const DOMAIN: &str = "bigstyle";

/// The template of that catalog: every message these pages can show, for a
/// program that checks the words it searches them by.
pub const TEMPLATE: &str = include_str!("../../../po/bigstyle.pot");

/// `msgid` in the person's language.
#[must_use]
pub fn tr(msgid: &str) -> String {
    gettextrs::dgettext(DOMAIN, msgid)
}

/// Bind the catalog and load the pages' styles. Call once GTK is initialized,
/// before the first page.
pub fn init() {
    // Without its catalog the pages show their English words.
    if let Err(error) = gettextrs::bindtextdomain(DOMAIN, "/usr/share/locale")
        .and_then(|_| gettextrs::bind_textdomain_codeset(DOMAIN, "UTF-8"))
    {
        log::warn!("BigStyle's translations were not bound: {error}");
    }
    big_gtk_kit::css::install(
        include_str!("style.css"),
        gtk::STYLE_PROVIDER_PRIORITY_APPLICATION,
    );
}
