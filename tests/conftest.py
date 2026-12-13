import os

import pytest


@pytest.fixture(autouse=True, scope="session")
def saved_work_in_a_test_folder(tmp_path_factory):
    """Tests keep their 'saved work' in a throwaway folder, never in the real one."""
    folder = tmp_path_factory.mktemp("saved-work")
    old = os.environ.get("TAKE_CUTTER_SAVE_DIR")
    os.environ["TAKE_CUTTER_SAVE_DIR"] = str(folder)
    yield folder
    if old is None:
        os.environ.pop("TAKE_CUTTER_SAVE_DIR", None)
    else:
        os.environ["TAKE_CUTTER_SAVE_DIR"] = old
