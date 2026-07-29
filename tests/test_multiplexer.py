#!/usr/bin/env python3
"""What a multiplexer says it is holding, and what workmap does when it will
not say.

Every fixture in this file is output a real `tmux 3.6a` and a real `lsof`
produced on a macOS machine, captured with the same format string and the same
flags the code passes. Inventing that output would make these tests agree with
whatever the parser already does.

The one rule everything here protects: **a live tmux server always has at
least one pane**, because it exits when its last one closes. So an empty
answer is never "this server holds nothing", it is "the query failed", and
confusing the two drops the claim on every process in every pane of a live
server.
"""
from __future__ import annotations

import unittest
from unittest import mock

from _helpers import ps_table  # noqa: F401  (sets sys.path and redirects state)

from workmap import multiplexer, procs
from workmap.multiplexer import Pane, live_panes, parse_panes

# `tmux -L wmdesign list-panes -a -F '#{pane_pid} #{pane_dead}
#  #{session_attached} #{session_name}:#{window_index}.#{pane_index}'`
# against a server holding two sessions, one of them named with a space in it.
REAL_PANES = (
    "1307 0 0 live:0.0\n"
    "22143 0 0 live:1.0\n"
    "22145 0 0 my build:0.0\n"
)

# `lsof -a -U -p 1305 -Fn` against the same server. The second name is the
# other end of a connected socket, which is a kernel address and not a path.
REAL_LSOF = (
    "p1305\n"
    "f6\n"
    "n/private/tmp/tmux-1000/wmdesign\n"
    "f8\n"
    "n->0x3552409091cdf833\n"
)

TMUX = "tmux -L wmdesign -f /dev/null new-session -d -s live"
SCREEN = "/usr/bin/SCREEN -d -m -S build /bin/zsh"


def rows(*pairs):
    return [{"pid": pid, "ppid": 1, "cmd": cmd, "tty": ""} for pid, cmd in pairs]


class ReadingWhatTmuxSaid(unittest.TestCase):
    def test_every_pane_is_read_from_real_output(self):
        found = parse_panes(REAL_PANES)
        self.assertEqual([p.pid for p in found], [1307, 22143, 22145])

    def test_a_session_name_with_a_space_does_not_shift_the_fields(self):
        """The pid is read before any text somebody chose can move.

        A session name is whatever the user typed. Putting it last and reading
        with a bounded split is what keeps `my build` from being parsed as two
        fields and pairing a where with the wrong pid.
        """
        found = parse_panes(REAL_PANES)
        self.assertEqual(found[2], Pane(pid=22145, where="tmux my build:0.0",
                                        attached=False))

    def test_a_dead_pane_is_not_a_live_one(self):
        """`remain-on-exit` leaves a pane whose process has gone.

        Its pane_pid names a number the OS is free to hand out again, so
        treating it as live would eventually protect an unrelated process that
        inherited it.
        """
        found = parse_panes("500 1 0 live:0.0\n501 0 0 live:0.1\n")
        self.assertEqual([p.pid for p in found], [501])

    def test_attached_is_read_but_does_not_decide_anything(self):
        found = parse_panes("500 0 1 live:0.0\n501 0 0 work:0.0\n")
        self.assertEqual([p.attached for p in found], [True, False])

    def test_a_session_name_that_could_move_the_cursor_is_not_printed(self):
        """This ends up beside a prompt somebody is about to answer y to."""
        found = parse_panes("500 0 0 \x1b[2Jgotcha:0.0\n")
        self.assertEqual(found[0].where, "tmux a session")

    def test_a_line_that_makes_no_sense_is_skipped_not_guessed_at(self):
        found = parse_panes("garbage\n\n500 0 0 live:0.0\nnot-a-pid 0 0 x:0.0\n")
        self.assertEqual([p.pid for p in found], [500])


class NothingRunsWithoutAMultiplexer(unittest.TestCase):
    """A scan on a machine with no tmux must not gain a single subprocess.

    Measured: reading the process table for multiplexers costs 1.8ms over
    ~1000 rows, and that is the whole cost when there is none.
    """

    def test_no_subprocess_is_started(self):
        table = rows((100, "npm run dev"), (101, "/usr/sbin/screencapture -x"))
        with mock.patch.object(multiplexer, "run_partial",
                               side_effect=AssertionError("ran tmux")), \
             mock.patch.object(multiplexer, "unix_socket_paths",
                               side_effect=AssertionError("ran lsof")):
            found = live_panes(table)
        self.assertEqual((found.live, found.asked, found.unasked), ([], [], []))


class AskingTheServersThatAreRunning(unittest.TestCase):
    def test_the_socket_comes_from_the_server_not_from_a_directory(self):
        """Listing tmux's socket directory misses `-S /some/path`, misses a
        `$TMUX_TMPDIR` somebody else set, and finds sockets of servers that
        died. The running server knows where its own socket is."""
        asked = []

        def fake_tmux(cmd, **kw):
            asked.append(cmd)
            return REAL_PANES

        with mock.patch.object(procs, "run_partial", return_value=REAL_LSOF), \
             mock.patch.object(multiplexer, "run_partial", side_effect=fake_tmux):
            found = live_panes(rows((1305, TMUX)))
        self.assertEqual(asked[0][:3], ["tmux", "-S",
                                        "/private/tmp/tmux-1000/wmdesign"])
        self.assertEqual([p.pid for p in found.live], [1307, 22143, 22145])
        self.assertEqual(found.asked, [1305])
        self.assertEqual(found.unasked, [])

    def test_a_socket_that_is_only_a_kernel_address_is_not_a_socket(self):
        """lsof reports the far end of a connected socket as `->0x...`, which
        names nothing that can be asked. A server with only those has no
        socket, so it could not be asked, so it holds everything."""
        only_addresses = "p1305\nf8\nn->0x3552409091cdf833\n"
        with mock.patch.object(procs, "run_partial", return_value=only_addresses), \
             mock.patch.object(multiplexer, "run_partial",
                               side_effect=AssertionError("asked with no socket")):
            found = live_panes(rows((1305, TMUX)))
        self.assertEqual(found.unasked, [1305])
        self.assertEqual(found.live, [])


class AServerThatWouldNotAnswerHoldsEverything(unittest.TestCase):
    """Every way of failing to ask lands in the same place, by construction.

    The set starts as every multiplexer and only loses the ones that named a
    live pane, so a way of failing nobody thought of is protective too.
    """

    def each_failure(self):
        yield "tmux is not on PATH, or it timed out", ""
        yield "no server on that socket (tmux prints it to stderr)", ""
        yield "an answer that does not parse", "sorry, what?\n"
        yield "an answer with only dead panes in it", "500 1 0 live:0.0\n"

    def test_none_of_them_frees_what_the_server_is_holding(self):
        for why, answer in self.each_failure():
            with self.subTest(why=why):
                with mock.patch.object(procs, "run_partial",
                                       return_value=REAL_LSOF), \
                     mock.patch.object(multiplexer, "run_partial",
                                       return_value=answer):
                    found = live_panes(rows((1305, TMUX)))
                self.assertEqual(found.unasked, [1305], why)
                self.assertEqual(found.asked, [], why)

    def test_one_server_answering_does_not_speak_for_another(self):
        two = ("p1305\nf6\nn/tmp/a\np1400\nf6\nn/tmp/b\n")

        def one_works(cmd, **kw):
            return REAL_PANES if cmd[2] == "/tmp/a" else ""

        with mock.patch.object(procs, "run_partial", return_value=two), \
             mock.patch.object(multiplexer, "run_partial", side_effect=one_works):
            found = live_panes(rows((1305, TMUX), (1400, TMUX)))
        self.assertEqual(found.asked, [1305])
        self.assertEqual(found.unasked, [1400])


class WhatCannotBeAskedIsNeverAsked(unittest.TestCase):
    """screen, zellij, dtach, abduco and byobu are not queried at all.

    Measured for screen on this machine: `screen -ls` names sessions and stops
    there, `screen -Q` arrived in 4.5 and this is 4.00.03, and screen 4 talks
    over FIFOs so `lsof -U` finds no socket to ask through. The other four are
    not measured, and land here for the same reason: not being asked is what
    makes them keep everything under them.
    """

    def test_screen_is_not_asked_and_still_holds(self):
        with mock.patch.object(multiplexer, "unix_socket_paths",
                               return_value={}) as lsof, \
             mock.patch.object(multiplexer, "run_partial",
                               side_effect=AssertionError("asked screen")):
            found = live_panes(rows((900, SCREEN)))
        self.assertEqual(found.unasked, [900])
        self.assertEqual(lsof.call_args[0][0], [], "screen was offered to lsof")

    def test_the_four_nobody_has_measured_are_protected_the_same_way(self):
        for cmd in ("zellij --session work", "dtach -a /tmp/s",
                    "abduco -a build", "byobu"):
            with self.subTest(cmd=cmd):
                with mock.patch.object(multiplexer, "unix_socket_paths",
                                       return_value={}):
                    found = live_panes(rows((900, cmd)))
                self.assertEqual(found.unasked, [900])


class ReadingLsofsSockets(unittest.TestCase):
    def test_paths_are_kept_and_kernel_addresses_are_not(self):
        with mock.patch.object(procs, "run_partial", return_value=REAL_LSOF):
            self.assertEqual(procs.unix_socket_paths([1305]),
                             {1305: ["/private/tmp/tmux-1000/wmdesign"]})

    def test_a_pid_with_nothing_open_is_absent_rather_than_empty(self):
        with mock.patch.object(procs, "run_partial", return_value=""):
            self.assertEqual(procs.unix_socket_paths([1305]), {})

    def test_asking_about_nobody_runs_nothing(self):
        with mock.patch.object(procs, "run_partial",
                               side_effect=AssertionError("ran lsof")):
            self.assertEqual(procs.unix_socket_paths([]), {})


if __name__ == "__main__":
    unittest.main(verbosity=2)
