"""Stop an owned chat subprocess even when Windows tree termination is unavailable."""
import os
import subprocess


def terminate_chat_process(proc):
    """Stop the child and reap it; return a warning if descendants were not verified.

    Windows taskkill may be denied even though the Popen process handle permits
    termination. Never leave the chat reader blocked just because taskkill failed.
    Only the successful tree operation establishes descendant termination.
    """
    if proc.poll() is not None:
        return None
    warning = None
    if os.name == 'nt':
        try:
            result = subprocess.run(['taskkill', '/PID', str(proc.pid), '/T', '/F'],
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    creationflags=subprocess.CREATE_NO_WINDOW, timeout=3)
            if result.returncode:
                warning = 'Windows tree termination failed; descendant termination is not verified.'
        except (OSError, subprocess.TimeoutExpired):
            warning = 'Windows tree termination unavailable; descendant termination is not verified.'
    if proc.poll() is None:
        try:
            proc.terminate()
        except OSError:
            if proc.poll() is None:
                raise
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
    return warning
