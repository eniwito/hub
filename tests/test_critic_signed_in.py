"""A critic on the codex of this machine answers under a ChatGPT sign-in (tools/codex_critic_compat.py: the sign-in, its
backend and the model are stand-ins). Codex reads such a thread's settings again before each request, from its config
alone: a profile there that nothing selects ended every turn of a critic."""
import tests  # noqa: F401 — ignore this machine's settings
import os
import tempfile
import unittest

import platforms
from tests.test_critic_scope import real_codex
from tools import codex_critic_compat


@unittest.skipUnless(os.name != "nt" and real_codex(), "no codex here")
class SignedIn(unittest.TestCase):
    def test_a_critic_answers_and_answers_again_after_its_process_came_up_anew(self):
        run = os.path.realpath(tempfile.mkdtemp(prefix="critic-signed-in-"))
        self.addCleanup(platforms.current.rmtree, run)
        self.assertEqual(codex_critic_compat.problems(real_codex(), run), [])


if __name__ == "__main__":
    unittest.main()
