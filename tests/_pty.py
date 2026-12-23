"""A person at a terminal, for the question before the guards go (scripts/modules.py, confirm_guards_off). POSIX only."""
import os, re, select, subprocess, time


def on_a_pty(argv, env, answer, timeout=120, ask=rb"anything else stops here"):
    """Runs argv on a terminal of its own and types answer (callable: from the text so far) at the question, the first text that
    `ask` (a pattern) finds. Returns (exit code, text)."""
    import pty
    master, slave = pty.openpty()
    p = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True)
    os.close(slave)
    text, end, typed = b"", time.monotonic() + timeout, False
    try:
        while time.monotonic() < end:
            if select.select([master], [], [], 0.2)[0]:
                try:
                    got = os.read(master, 65536)
                except OSError:     # Linux: the other end closed
                    break
                if not got:
                    break
                text += got
            if not typed and re.search(ask, text):
                typed = True
                os.write(master, (answer(text.decode("utf-8", "replace")) + "\n").encode())
        return p.wait(timeout=30), text.decode("utf-8", "replace")
    finally:
        if p.poll() is None:
            p.kill()
            p.wait(timeout=10)
        os.close(master)


def right_code(text):
    return re.search(r"Type (\d{4}) ", text).group(1)
