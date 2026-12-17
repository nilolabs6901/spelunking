"""Who is using audio, read from the real Core Audio. Runs only on macOS.

Reading the list captures nothing and asks macOS for no permission.
"""

import sys

import pytest

if sys.platform != "darwin":
    pytest.skip("macOS only", allow_module_level=True)

from spelunking.mac.micuse import read_users  # noqa: E402
from spelunking.voice.micwatch import AudioUser  # noqa: E402


def test_the_list_holds_processes_with_real_pids():
    users = read_users()
    assert isinstance(users, list)
    assert all(isinstance(user, AudioUser) and user.pid > 0 for user in users)
    assert all(isinstance(user.bundle_id, str) for user in users)


def test_reading_it_many_times_neither_fails_nor_grows():
    sizes = [len(read_users()) for _ in range(20)]
    assert max(sizes) - min(sizes) <= 5
