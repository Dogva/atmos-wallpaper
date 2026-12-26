// Shared by desktop playback and Studio. Keep deadlines tied to the scheduled
// frame, so small timer overruns don't accumulate. Drop missed frames on stalls.
use crate::library::{clock_visible, moving};
use serde_json::Value;
use std::time::{Duration, Instant};

fn next_frame(due: Instant, now: Instant, fps: u64) -> Instant {
    let interval = Duration::from_secs_f64(1. / fps as f64);
    let next = due + interval;
    if next <= now {
        now + interval
    } else {
        next
    }
}

#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub enum Visibility {
    #[default]
    Clear,
    Partial,
    Hidden,
}

impl Visibility {
    pub fn rate(self, fps: u64, paused: bool) -> u64 {
        match self {
            _ if paused => 0,
            Self::Hidden => 0,
            Self::Partial => fps.min(10),
            Self::Clear => fps,
        }
    }
}

// A new or edited scene already has a frame. Stills never need another render,
// and clocks only need a deadline at the next change of minute.
pub struct Schedule {
    pub moving: bool,
    pub due: Option<Instant>,
    pub time: f64,
    last: Instant,
    rate: u64,
}

impl Schedule {
    pub fn new(s: &Value, now: Instant, time: f64, rate: u64) -> Self {
        let moving = moving(s);
        let due = if moving {
            (rate > 0).then(|| next_frame(now, now, rate))
        } else if clock_visible(s) {
            Some(now + crate::library::until_next_minute())
        } else {
            None
        };
        Self {
            moving,
            due,
            time,
            last: now,
            rate,
        }
    }

    pub fn update(&mut self, now: Instant, rate: u64) -> bool {
        if rate != self.rate {
            // Never simulate the time spent paused, asleep or behind a window.
            if self.rate == 0 {
                self.last = now;
            }
            if self.moving && rate > 0 {
                self.due = Some(now);
            }
            self.rate = rate;
        }
        if rate == 0 {
            return false;
        }
        let Some(due) = self.due.filter(|&t| now >= t) else {
            return false;
        };
        self.due = Some(if self.moving {
            self.time += now
                .saturating_duration_since(self.last)
                .as_secs_f64()
                .min(1.);
            self.last = now;
            next_frame(due, now, rate)
        } else {
            now + crate::library::until_next_minute()
        });
        true
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::library::START;
    use serde_json::json;

    #[test]
    fn respect_user_caps_and_background_state() {
        assert_eq!(Visibility::Clear.rate(60, false), 60);
        assert_eq!(Visibility::Partial.rate(60, false), 10);
        assert_eq!(Visibility::Partial.rate(5, false), 5);
        assert_eq!(Visibility::Hidden.rate(60, false), 0);
        assert_eq!(Visibility::Clear.rate(60, true), 0);
    }

    #[test]
    fn deadlines_resist_jitter_and_skip_missed_frames() {
        let start = Instant::now();
        let mut due = start;
        for _ in 0..60 {
            due = next_frame(due, due + Duration::from_millis(2), 60);
        }
        assert!(((due - start).as_secs_f64() - 1.).abs() < 0.000001);
        let late = start + Duration::from_secs(5);
        assert_eq!(next_frame(due, late, 10), late + Duration::from_millis(100));
        assert_eq!(next_frame(due, start, 10), due + Duration::from_millis(100));
    }

    #[test]
    fn focus_resumes_immediately_without_catching_up() {
        let start = Instant::now();
        let mut schedule = Schedule::new(&START["last-train"], start, 0., 60);
        let at = |ms| start + Duration::from_millis(ms);
        assert!(!schedule.update(start, 60));
        assert!(schedule.update(at(17), 60));
        assert!(schedule.update(at(20), 10));
        assert!(!schedule.update(at(119), 10));
        assert!(schedule.update(at(120), 10));
        assert!(schedule.update(at(130), 60));
        assert!(!schedule.update(at(140), 0));
        assert!(!schedule.update(at(60000), 0));
        assert!(schedule.update(at(90000), 60));
        assert!((schedule.time - 0.13).abs() < 0.000001);
        assert!(!schedule.update(at(90001), 60));
    }

    #[test]
    fn initially_hidden_waits_for_focus() {
        let now = Instant::now();
        let mut schedule = Schedule::new(&START["last-train"], now, 3., 0);
        assert!(schedule.due.is_none());
        assert!(schedule.update(now + Duration::from_secs(60), 60));
        assert_eq!(schedule.time, 3.);
    }

    #[test]
    fn stills_and_clocks_do_not_animate_on_visibility_changes() {
        let now = Instant::now();
        let mut still = Schedule::new(&json!({"layers":[]}), now, 0., 60);
        assert!(still.due.is_none());
        assert!(!still.update(now + Duration::from_secs(86400), 10));
        let mut clock = Schedule::new(&json!({"layers":[{"type":"clock"}]}), now, 0., 60);
        let tick = clock.due.unwrap();
        assert!(!clock.update(now, 10));
        assert!(!clock.update(tick, 0));
        assert!(clock.update(tick, 60));
        assert!(!clock.update(tick, 60));
    }
}
