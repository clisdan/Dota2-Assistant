"""The alert schedule and the engine that fires it."""
import unittest

from timings import AlertEngine, Timings, alerts_between, format_clock, upcoming

ALL = {"stack", "power", "wisdom", "tormentor", "drag"}


def at(minute: int, second: int = 0) -> int:
    return minute * 60 + second


def called(alerts) -> list:
    return [(format_clock(alert.time), alert.text) for alert in alerts]


class ScheduleTests(unittest.TestCase):
    def schedule(self, enabled, until, timings=None, after=-90):
        return alerts_between(after, until, timings or Timings(), enabled)

    def test_stack_is_called_every_minute_from_minute_one(self):
        self.assertEqual(called(self.schedule({"stack"}, at(3, 59))), [
            ("1:43", "Prepare to stack"), ("1:51", "Stack now"),
            ("2:43", "Prepare to stack"), ("2:51", "Stack now"),
            ("3:43", "Prepare to stack"), ("3:51", "Stack now"),
        ])

    def test_no_stack_call_before_the_camps_exist(self):
        self.assertEqual(self.schedule({"stack"}, at(0, 59)), [])

    def test_power_rune_warning_is_thirty_seconds_before_each_rune(self):
        self.assertEqual(called(self.schedule({"power"}, at(10))), [
            ("5:30", "Power rune spawning"), ("7:30", "Power rune spawning"),
            ("9:30", "Power rune spawning"),
        ])

    def test_wisdom_shrine_has_a_warning_and_an_active_call(self):
        self.assertEqual(called(self.schedule({"wisdom"}, at(15))), [
            ("6:30", "Prepare for wisdom shrine"), ("7:00", "Wisdom shrine is active"),
            ("13:30", "Prepare for wisdom shrine"), ("14:00", "Wisdom shrine is active"),
        ])

    def test_wisdom_shrine_keeps_going_in_a_long_match(self):
        late = self.schedule({"wisdom"}, at(64), after=at(60))
        self.assertEqual(called(late), [("62:30", "Prepare for wisdom shrine"),
                                        ("63:00", "Wisdom shrine is active")])

    def test_tormentor_is_called_once(self):
        self.assertEqual(called(self.schedule({"tormentor"}, at(90))), [
            ("14:30", "Prepare for Tormentor"), ("15:00", "Tormentor has spawned"),
        ])

    def test_drag_reminder_stops_after_the_laning_minutes(self):
        alerts = self.schedule({"drag"}, at(30))
        self.assertEqual(len(alerts), 12)
        self.assertEqual(format_clock(alerts[0].time), "0:10")
        self.assertEqual(format_clock(alerts[-1].time), "5:40")

    def test_nothing_enabled_means_nothing_scheduled(self):
        self.assertEqual(self.schedule(set(), at(60)), [])

    def test_window_excludes_its_start_and_includes_its_end(self):
        alerts = self.schedule({"stack"}, at(1, 51), after=at(1, 43))
        self.assertEqual(called(alerts), [("1:51", "Stack now")])

    def test_alerts_at_the_same_second_come_in_a_fixed_order(self):
        both = self.schedule({"wisdom", "power"}, at(13, 30), after=at(13, 29))
        self.assertEqual([alert.feature for alert in both], ["power", "wisdom"])

    def test_changed_timings_move_the_calls(self):
        timings = Timings(stack_warn=35, stack_go=52, tormentor_first=20)
        self.assertEqual(called(self.schedule({"stack"}, at(1, 59), timings)),
                         [("1:35", "Prepare to stack"), ("1:52", "Stack now")])
        self.assertEqual(called(self.schedule({"tormentor"}, at(90), timings)),
                         [("19:30", "Prepare for Tormentor"), ("20:00", "Tormentor has spawned")])

    def test_no_warning_time_means_no_warning_call(self):
        alerts = self.schedule({"wisdom", "tormentor"}, at(15), Timings(wisdom_lead=0, tormentor_lead=0))
        self.assertEqual(called(alerts), [
            ("7:00", "Wisdom shrine is active"), ("14:00", "Wisdom shrine is active"),
            ("15:00", "Tormentor has spawned"),
        ])


class EngineTests(unittest.TestCase):
    def play(self, readings, enabled=ALL, timings=None, engine=None):
        engine = engine or AlertEngine()
        spoken = []
        for clock in readings:
            spoken += engine.advance(clock, timings or Timings(), enabled)
        return spoken

    def test_a_whole_match_speaks_every_alert_exactly_once(self):
        spoken = self.play(range(-90, at(60) + 1))
        self.assertEqual(spoken, alerts_between(-90, at(60), Timings(), ALL))
        self.assertEqual(len(spoken), len({(alert.time, alert.text) for alert in spoken}))
        self.assertGreater(len(spoken), 150)

    def test_repeated_readings_do_not_repeat_an_alert(self):
        readings = [clock for clock in range(at(1), at(3)) for _ in range(5)]
        self.assertEqual(called(self.play(readings, {"stack"})), [
            ("1:43", "Prepare to stack"), ("1:51", "Stack now"),
            ("2:43", "Prepare to stack"), ("2:51", "Stack now"),
        ])

    def test_skipped_seconds_do_not_lose_an_alert(self):
        expected = alerts_between(0, at(20), Timings(), ALL)
        for step in (2, 3):
            with self.subTest(step=step):
                self.assertEqual(self.play(range(0, at(20) + 1, step)), expected)

    def test_joining_a_match_late_does_not_replay_the_past(self):
        spoken = self.play(range(at(30), at(31)))
        self.assertEqual(called(spoken), [("30:43", "Prepare to stack"), ("30:51", "Stack now")])

    def test_a_jump_forward_drops_alerts_that_are_too_old(self):
        self.assertEqual(self.play([at(1), at(10)]), [])
        self.assertEqual(called(self.play([at(1, 40), at(1, 52)], {"stack"})),
                         [("1:51", "Stack now")])

    def test_a_pause_speaks_nothing_and_play_resumes_cleanly(self):
        readings = [at(1, 42)] * 30 + [at(1, 43), at(1, 44)]
        self.assertEqual(called(self.play(readings, {"stack"})), [("1:43", "Prepare to stack")])

    def test_a_new_match_gets_its_alerts_again(self):
        engine = AlertEngine()
        first = self.play(range(-90, at(2)), {"stack"}, engine=engine)
        second = self.play(range(-90, at(2)), {"stack"}, engine=engine)
        self.assertEqual(called(first), [("1:43", "Prepare to stack"), ("1:51", "Stack now")])
        self.assertEqual(second, first)

    def test_switching_an_alert_on_mid_match_only_affects_the_future(self):
        engine = AlertEngine()
        self.assertEqual(self.play(range(at(1), at(2)), set(), engine=engine), [])
        later = self.play(range(at(2), at(3)), {"stack"}, engine=engine)
        self.assertEqual(called(later), [("2:43", "Prepare to stack"), ("2:51", "Stack now")])


class UpcomingTests(unittest.TestCase):
    def test_lists_the_next_calls_in_order(self):
        labels = [(format_clock(alert.time), alert.label)
                  for alert in upcoming(at(13, 24), Timings(), ALL - {"drag"})]
        self.assertEqual(labels, [
            ("13:30", "Power rune warning"), ("13:30", "Wisdom shrine warning"),
            ("13:43", "Prepare to stack"), ("13:51", "Stack now"),
        ])

    def test_finds_a_call_that_is_far_away(self):
        self.assertEqual(called(upcoming(0, Timings(), {"tormentor"})), [
            ("14:30", "Prepare for Tormentor"), ("15:00", "Tormentor has spawned")])

    def test_is_empty_when_nothing_is_left(self):
        self.assertEqual(upcoming(at(16), Timings(), {"tormentor"}), [])
        self.assertEqual(upcoming(at(5), Timings(), set()), [])


class TimingsTests(unittest.TestCase):
    def test_saved_values_are_loaded(self):
        timings = Timings.from_dict({"tormentor_first": "20", "stack_go": 52})
        self.assertEqual((timings.tormentor_first, timings.stack_go), (20, 52))

    def test_missing_or_bad_values_fall_back_to_defaults(self):
        timings = Timings.from_dict({"stack_warn": None, "power_every": "soon"})
        self.assertEqual(timings, Timings())

    def test_out_of_range_values_are_pulled_into_range(self):
        timings = Timings.from_dict({"stack_go": 75, "power_every": 0, "wisdom_lead": -5})
        self.assertEqual((timings.stack_go, timings.power_every, timings.wisdom_lead), (59, 1, 0))

    def test_clock_text(self):
        self.assertEqual([format_clock(seconds) for seconds in (0, 9, 75, 3600, -45, -90)],
                         ["0:00", "0:09", "1:15", "60:00", "-0:45", "-1:30"])


if __name__ == "__main__":
    unittest.main()
