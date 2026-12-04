from __future__ import annotations

import fcntl
import os
import signal
import sys
import tempfile
import unittest
from pathlib import Path

import gi

gi.require_version('Vte', '3.91')
from gi.repository import GLib, Vte  # noqa: E402

from kodex_ide.ui_terminal import shell_argv


class TerminalTests(unittest.TestCase):
    def test_shell_argv_uses_configured_shell_or_safe_fallback(self):
        self.assertEqual(shell_argv({'SHELL': '/bin/sh'}), ['/bin/sh', '-i'])
        self.assertIn(Path(shell_argv({'SHELL': '/not/a/real/shell'})[0]).name, ('bash', 'sh'))

    def test_vte_pty_runs_child_in_project_directory_and_carries_input(self):
        with tempfile.TemporaryDirectory() as cwd:
            pty = Vte.Pty.new_sync(Vte.PtyFlags.DEFAULT, None)
            self.assertTrue(pty.set_size(24, 80))
            _ok, rows, columns = pty.get_size()
            self.assertEqual((rows, columns), (24, 80))

            fd = pty.get_fd()
            flags = fcntl.fcntl(fd, fcntl.F_GETFL)
            fcntl.fcntl(fd, fcntl.F_SETFL, flags | os.O_NONBLOCK)
            loop = GLib.MainLoop()
            output = bytearray()
            state = {'pid': None, 'ready': False, 'exited': False, 'status': None}

            def read_output(_fd, _condition):
                try:
                    chunk = os.read(fd, 65536)
                except BlockingIOError:
                    return True
                except OSError:
                    return False
                if not chunk:
                    return False
                output.extend(chunk)
                if b'PTY_READY' in output and not state['ready']:
                    state['ready'] = True
                    os.write(fd, b'input-from-test\n')
                return True

            def child_done(pid, status, *_args):
                state['exited'] = True
                state['status'] = status
                loop.quit()

            def spawned(source, result, _user_data):
                try:
                    _ok, pid = source.spawn_finish(result)
                except GLib.Error as error:
                    self.fail(f'PTY child failed to spawn: {error}')
                    loop.quit()
                    return
                state['pid'] = pid
                GLib.io_add_watch(fd, GLib.PRIORITY_DEFAULT,
                                  GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR, read_output)
                GLib.child_watch_add(GLib.PRIORITY_DEFAULT, pid, child_done)

            code = (
                'import os,sys; '
                'print("PTY_READY", flush=True); '
                'line=sys.stdin.readline().strip(); '
                'print("CWD="+os.getcwd(), flush=True); '
                'print("INPUT="+line, flush=True)'
            )
            pty.spawn_async(
                working_directory=cwd,
                argv=[sys.executable, '-u', '-c', code],
                envv=None,
                spawn_flags=GLib.SpawnFlags.DEFAULT,
                child_setup=None,
                timeout=-1,
                cancellable=None,
                callback=spawned,
                user_data=None,
            )
            GLib.timeout_add_seconds(5, lambda: (loop.quit(), False)[1])
            loop.run()
            try:
                os.read(fd, 65536)
            except (BlockingIOError, OSError):
                pass
            if state['pid'] and not state['exited']:
                try:
                    os.kill(state['pid'], signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    os.waitpid(state['pid'], 0)
                except ChildProcessError:
                    pass
            text = output.decode(errors='replace')
            self.assertTrue(state['exited'], f'PTY child timed out: {text}')
            self.assertEqual(state['status'], 0)
            self.assertIn(f'CWD={cwd}', text)
            self.assertIn('INPUT=input-from-test', text)


if __name__ == '__main__':
    unittest.main()
