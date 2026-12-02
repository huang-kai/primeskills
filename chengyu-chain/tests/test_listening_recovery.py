"""重放播报后 3→0 的状态，使用实际 Session/VoiceInput，替换原厂服务。"""
from contextlib import contextmanager
from types import ModuleType, SimpleNamespace
import sys
import unittest
from unittest.mock import patch

from chengyu_game.simulation import Fixture
from chengyu_game.support import AudioError, Cancelled


@contextmanager
def native_service(fixture, *, confirm=True, failure=None):
    services = ModuleType('aimdk_msgs.srv')
    services.StartVoiceInteraction = SimpleNamespace(Request=lambda: SimpleNamespace(
        header=SimpleNamespace(header=SimpleNamespace(stamp=None)), source_app='',
        start_wakeup=False, play_wakeup_response=True))
    calls = []
    def call(client, request, **kwargs):
        kwargs['before_submit']()
        calls.append(request)
        fixture.clock.value += 2
        if failure:
            raise failure
        if confirm:
            fixture.robot.state(1)
    original_now = fixture.clock.now
    def now():
        stamp = original_now()
        stamp.to_msg = lambda: stamp
        return stamp
    with patch.dict(sys.modules, {'aimdk_msgs': ModuleType('aimdk_msgs'), 'aimdk_msgs.srv': services}), \
            patch.object(fixture.robot.node, 'create_client', create=True), \
            patch.object(fixture.robot.node, 'destroy_client', create=True) as destroy, \
            patch.object(fixture.robot, 'call', call, create=True), \
            patch.object(fixture.clock, 'now', now):
        yield calls, destroy


def end_playback_idle(fixture):
    play = fixture.media.play
    def idle(data, on_finished=None, **kwargs):
        play(data, **kwargs)
        fixture.robot.state(0)
        if on_finished:
            on_finished()
    fixture.media.play = idle


class ListeningRecoveryTests(unittest.TestCase):
    def test_answers_after_idle_playback_reach_asr_without_manual_wakeup(self):
        with Fixture([{'text': '一马当先'}, {'text': '人山人海'}, {'text': '不玩了'}]) as fixture:
            end_playback_idle(fixture)
            with native_service(fixture) as (calls, destroy):
                result = fixture.session.run()
            self.assertEqual(result['reason'], 'user_exit')
            self.assertEqual(fixture.session.game.snapshot()['total_successes'], 2)
            self.assertEqual(len(calls), 3)
            self.assertEqual(destroy.call_count, 3)
            self.assertTrue(all(r.start_wakeup and not r.play_wakeup_response for r in calls))
            self.assertTrue(all(r.source_app == 'chengyu-chain' for r in calls))

    def test_answer_timer_starts_after_listening_confirmation(self):
        with Fixture() as fixture, native_service(fixture):
            fixture.session.game.start()
            fixture.robot.state(0)
            began = fixture.clock()
            fixture.session.listen(reset_question=True)
            self.assertEqual(fixture.clock(), began + 2)
            self.assertEqual(fixture.session.wait_started, fixture.clock())
            self.assertEqual(fixture.voice.deadline, fixture.clock() + 10)
            self.assertEqual(fixture.session.inactivity_deadline, fixture.clock() + 120)

    def test_accepted_request_without_listening_fails_without_answer_timer(self):
        with Fixture() as fixture, native_service(fixture, confirm=False) as (calls, destroy):
            fixture.robot.state(0)
            began = fixture.clock()
            with self.assertRaisesRegex(AudioError, '收音'):
                fixture.session.listen()
            self.assertLess(fixture.clock() - began, 8)
            self.assertFalse(fixture.voice.active)
            self.assertIsNone(fixture.session.wait_started)
            self.assertEqual(len(calls), 1)
            destroy.assert_called_once()

    def test_rpc_failure_or_cancellation_is_not_retried(self):
        for error in (AudioError('请求超时'), Cancelled('退出')):
            with self.subTest(error=type(error).__name__), Fixture() as fixture, \
                    native_service(fixture, failure=error) as (calls, destroy):
                fixture.robot.state(0)
                with self.assertRaises(type(error)):
                    fixture.session.listen()
                self.assertFalse(fixture.voice.active)
                self.assertIsNone(fixture.session.wait_started)
                self.assertEqual(len(calls), 1)
                destroy.assert_called_once()

    def test_speaking_transition_finishes_before_recovery(self):
        with Fixture() as fixture, native_service(fixture) as (calls, _):
            fixture.robot.state(3)
            def finish(robot):
                self.assertEqual(calls, [])
                robot.on_spin = None
                robot.state(0)
            fixture.robot.on_spin = finish
            fixture.session.listen()
            self.assertEqual(fixture.voice.state, 1)
            self.assertEqual(len(calls), 1)

    def test_existing_listening_does_not_force_another_wakeup(self):
        with Fixture() as fixture, native_service(fixture) as (calls, _):
            fixture.session.listen()
            self.assertEqual(calls, [])
            self.assertTrue(fixture.voice.active)

    def test_speaking_timeout_never_interrupts_or_opens_answer_window(self):
        with Fixture() as fixture, native_service(fixture) as (calls, _):
            fixture.robot.state(3)
            began = fixture.clock()
            with self.assertRaisesRegex(AudioError, '播报状态'):
                fixture.session.listen()
            self.assertLess(fixture.clock() - began, 6)
            self.assertEqual(calls, [])
            self.assertFalse(fixture.voice.active)

    def test_state_confirmation_can_arrive_after_rpc_response(self):
        with Fixture() as fixture, native_service(fixture, confirm=False):
            fixture.robot.state(0)
            confirm_at = fixture.clock() + 3
            def confirm(robot):
                if fixture.clock() >= confirm_at:
                    robot.on_spin = None
                    robot.state(1)
            fixture.robot.on_spin = confirm
            fixture.session.listen()
            self.assertGreaterEqual(fixture.session.wait_started, confirm_at)
            self.assertTrue(fixture.voice.active)

    def test_recovery_does_not_extend_existing_inactivity_deadline(self):
        with Fixture() as fixture, native_service(fixture):
            fixture.session.inactivity_deadline = fixture.clock() + 60
            deadline = fixture.session.inactivity_deadline
            fixture.robot.state(0)
            fixture.session.listen()
            self.assertEqual(fixture.session.inactivity_deadline, deadline)


if __name__ == '__main__':
    unittest.main()
