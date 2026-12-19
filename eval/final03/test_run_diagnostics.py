import json
import unittest

from run_agents import safe_exception


def test_failed_research_preparation_uses_explicit_direct_choice():
    from run_agents import recover_plan_choice

    class Response:
        def raise_for_status(self):
            pass
        def json(self):
            return {'decision': 'direct', 'handle': 'known-handle', 'version': 1}

    class Client:
        calls = []
        def post(self, url, *, headers, json):
            self.calls.append((url, json))
            return Response()

    client = Client()
    preview = recover_plan_choice(client, '/sessions/1', {}, {'prompt': '问题'},
                                  {'decision': 'choose', 'handle': None})
    assert preview['handle'] == 'known-handle'
    assert client.calls[0][1]['preference'] == 'direct'


class HarnessDiagnosticTest(unittest.TestCase):
    def test_stack_excludes_exception_message_and_local_values(self):
        def fail():
            raise TypeError("SECRET_SENTINEL")

        try:
            fail()
        except TypeError as error:
            diagnostic = safe_exception(error)

        self.assertEqual(diagnostic['error_type'], 'TypeError')
        self.assertEqual(diagnostic['frames'][-1]['function'], 'fail')
        self.assertNotIn('SECRET_SENTINEL', json.dumps(diagnostic))
