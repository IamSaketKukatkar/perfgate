"""Run one command and print its measurements. Used on Linux only.

Why a separate, tiny process? On Linux, a process's peak memory
(``ru_maxrss``) is never reported as smaller than the peak memory of the
process that started it: when a program starts, Linux carries the old memory
peak over. If PerfGate started the command itself, every command would look
at least as big as PerfGate (over 100 MB inside the test suite). So PerfGate
starts this small script, and this script starts the command.

It imports only ``os``, ``sys`` and ``time`` to stay as small as possible, and
prints one line: wall seconds, CPU seconds, peak memory in KB, exit code.
"""

import os
import sys
import time


def main() -> None:
    cmd = sys.argv[1:]
    devnull = os.open(os.devnull, os.O_WRONLY)
    start = time.perf_counter()
    pid = os.fork()
    if pid == 0:  # the child: silence output, then become the command
        os.dup2(devnull, 1)
        os.dup2(devnull, 2)
        try:
            os.execvp(cmd[0], cmd)
        except OSError:
            os._exit(127)  # the shell's code for "command not found"
    _, status, usage = os.wait4(pid, 0)
    wall = time.perf_counter() - start
    code = os.waitstatus_to_exitcode(status)
    print(wall, usage.ru_utime + usage.ru_stime, usage.ru_maxrss, code)


main()
