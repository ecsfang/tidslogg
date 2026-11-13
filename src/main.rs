//! tidslogg – Loggar veckovis användaraktivitet via GNOME DBus (idle-tid + skärmlås).
//!
//! Loggformat: ~/tidslogg.txt

use chrono::{Datelike, Duration as ChronoDuration, Local, NaiveDate, NaiveTime, Weekday};
use dbus::blocking::Connection;
use std::{
    fs::{self, OpenOptions},
    io::{BufRead, BufReader, Write},
    path::PathBuf,
    time::Duration,
};

// Inställningar
const IDLE_THRESHOLD_MS: u64 = 5 * 60 * 1_000; // 5 minuters inaktivitet
const POLL_INTERVAL_SECS: u64 = 60;            // Kolla varje minut

// ── DBus Funktioner ───────────────────────────────────────────────────────────

/// Hämtar idle-tid i millisekunder via GNOME Mutter IdleMonitor.
fn get_idle_ms(conn: &Connection) -> Result<u64, dbus::Error> {
    let proxy = conn.with_proxy(
        "org.gnome.Mutter.IdleMonitor",
        "/org/gnome/Mutter/IdleMonitor/Core",
        Duration::from_millis(2_000),
    );
    let (ms,): (u64,) =
        proxy.method_call("org.gnome.Mutter.IdleMonitor", "GetIdletime", ())?;
    Ok(ms)
}

/// Kontrollerar om skärmen är låst/aktiv via GNOME ScreenSaver.
/// Returnerar true om skärmsläckaren är aktiv (skärmen låst).
fn is_screen_locked(conn: &Connection) -> bool {
    let proxy = conn.with_proxy(
        "org.gnome.ScreenSaver",
        "/org/gnome/ScreenSaver",
        Duration::from_millis(2_000),
    );
    
    // Vi mappar resultatet till en bool. Vid fel (t.ex. om interfacet saknas)
    // antar vi 'false' för att inte sluta logga helt, men i GNOME bör detta finnas.
    let result: Result<(bool,), dbus::Error> = 
        proxy.method_call("org.gnome.ScreenSaver", "GetActive", ());

    match result {
        Ok((is_active,)) => is_active,
        Err(_) => false, // Fallback om DBus-anropet misslyckas
    }
}

// ── Logghantering ─────────────────────────────────────────────────────────────

fn log_path() -> PathBuf {
    let home = std::env::var("HOME").unwrap_or_else(|_| "/tmp".to_string());
    PathBuf::from(home).join("tidslogg.txt")
}

fn get_monday(date: NaiveDate) -> NaiveDate {
    let days_from_monday = date.weekday().num_days_from_monday();
    date - ChronoDuration::days(days_from_monday as i64)
}

fn read_lines() -> Vec<String> {
    match fs::File::open(log_path()) {
        Ok(f) => BufReader::new(f)
            .lines()
            .filter_map(|l| l.ok())
            .filter(|l| !l.trim().is_empty())
            .collect(),
        Err(_) => Vec::new(),
    }
}

fn update_weekly_log(today: NaiveDate, current_time: NaiveTime) {
    let weekday = today.weekday();
    if weekday == Weekday::Sat || weekday == Weekday::Sun {
        return;
    }

    let monday_date = get_monday(today);
    let monday_prefix = monday_date.format("%Y-%m-%d").to_string();
    let mut lines = read_lines();
    
    let day_idx = weekday.num_days_from_monday() as usize;
    let start_col = 1 + (day_idx * 2);
    let stop_col = 2 + (day_idx * 2);

    let mut found = false;
    for line in &mut lines {
        if line.starts_with(&monday_prefix) {
            let mut parts: Vec<String> = line.split(',').map(|s| s.to_string()).collect();
            while parts.len() < 11 {
                parts.push("00:00".to_string());
            }

            let time_str = current_time.format("%H:%M").to_string();

            if parts[start_col] == "00:00" {
                parts[start_col] = time_str.clone();
                eprintln!("[tidslogg] Ny dag startad: {}", time_str);
            }
            parts[stop_col] = time_str;

            *line = parts.join(",");
            found = true;
            break;
        }
    }

    if !found {
        let mut parts = vec!["00:00".to_string(); 11];
        parts[0] = monday_prefix;
        let time_str = current_time.format("%H:%M").to_string();
        parts[start_col] = time_str.clone();
        parts[stop_col] = time_str;
        lines.push(parts.join(","));
    }

    lines.sort();

    if let Ok(mut f) = OpenOptions::new()
        .write(true)
        .create(true)
        .truncate(true)
        .open(log_path()) 
    {
        for line in lines {
            let _ = writeln!(f, "{}", line);
        }
    }
}

// ── Huvudloop ─────────────────────────────────────────────────────────────────

fn main() {
    eprintln!("[tidslogg] Startar med skärmlås-detektering – loggar till {:?}", log_path());

    let conn = Connection::new_session().unwrap_or_else(|e| {
        eprintln!("[tidslogg] Kunde inte ansluta till session-DBus: {}", e);
        std::process::exit(1);
    });

    loop {
        let now = Local::now();
        let today = now.date_naive();
        let current_time = now.time();

        // 1. Kolla om skärmen är låst
        let locked = is_screen_locked(&conn);

        // 2. Hämta idle-tid
        let idle_ms = get_idle_ms(&conn).unwrap_or(u64::MAX);

        // LOGIK: Vi räknar användaren som aktiv ENDAST om:
        // Skärmen är upplåst OCH idle-tiden är under tröskelvärdet.
        if !locked && idle_ms < IDLE_THRESHOLD_MS {
            update_weekly_log(today, current_time);
        } else if !locked && idle_ms >= IDLE_THRESHOLD_MS {
            // Användaren är inloggad men inaktiv (t.ex. lämnat datorn olåst)
            // Vi gör ingenting här, stopptid slutar uppdateras.
        }

        std::thread::sleep(Duration::from_secs(POLL_INTERVAL_SECS));
    }
}
