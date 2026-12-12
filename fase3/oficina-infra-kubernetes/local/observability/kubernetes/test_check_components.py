"""Independent correlation-proof and gateway privacy regressions, entirely offline."""
import base64
import json
import unittest

import check_components as check

TRACE = '1234567890abcdef1234567890abcdef'
OTHER = 'abcdef1234567890abcdef1234567890'


def attribute(key, value):
    return {'key': key, 'value': {'stringValue': value}}


def trace_fixture():
    return {'resourceSpans': [
        {'resource': {'attributes': [attribute('service.name', service)]}, 'scopeSpans': [{'spans': spans}]}
        for service, spans in [('oficina-gateway', [{'traceId': TRACE, 'spanId': '1' * 16, 'name': 'gateway', 'kind': 2}]),
            ('oficina-auth', [{'traceId': TRACE, 'spanId': '2' * 16, 'parentSpanId': '1' * 16, 'name': 'POST token', 'kind': 2},
                {'traceId': TRACE, 'spanId': '3' * 16, 'parentSpanId': '2' * 16, 'name': 'auth.client.lookup', 'kind': 3,
                 'attributes': [attribute('db.system.name', 'postgresql'), attribute('db.operation.name', 'SELECT')]}])]]}


class ComponentsCheckTest(unittest.TestCase):
    def test_trace_requires_gateway_auth_and_select_client_lookup_same_trace(self):
        self.assertTrue(check.trace_matches(trace_fixture(), TRACE))
        fixture = trace_fixture()
        for resource in fixture['resourceSpans']:
            for span in resource['scopeSpans'][0]['spans']:
                span['traceId'] = base64.b64encode(bytes.fromhex(TRACE)).decode()
        self.assertTrue(check.trace_matches(fixture, TRACE))

    def test_missing_service_wrong_db_kind_operation_or_trace_cannot_prove_correlation(self):
        for change in ('missing-gateway', 'missing-auth', 'db-not-client', 'db-not-select', 'auth-other-trace', 'db-other-trace', 'auth-wrong-parent', 'db-wrong-parent'):
            fixture = trace_fixture()
            auth = fixture['resourceSpans'][1]['scopeSpans'][0]['spans']
            if change == 'missing-gateway': fixture['resourceSpans'] = fixture['resourceSpans'][1:]
            elif change == 'missing-auth': fixture['resourceSpans'] = fixture['resourceSpans'][:1]
            elif change == 'db-not-client': auth[1]['kind'] = 2
            elif change == 'db-not-select': auth[1]['attributes'][1] = attribute('db.operation.name', 'INSERT')
            elif change == 'auth-other-trace':
                for span in auth: span['traceId'] = OTHER
            elif change == 'db-other-trace': auth[1]['traceId'] = OTHER
            elif change == 'auth-wrong-parent': auth[0]['parentSpanId'] = '9' * 16
            else: auth[1]['parentSpanId'] = '9' * 16
            with self.subTest(change=change):
                self.assertFalse(check.trace_matches(fixture, TRACE))

    def test_gateway_accepts_only_matching_successful_safe_json_record(self):
        record = {'TraceId': TRACE, 'DownstreamStatus': 200, 'RequestMethod': 'POST', 'RouterName': 'auth'}
        self.assertEqual(record, check.gateway_log('not json\n' + json.dumps(record), TRACE))
        for candidate in ({**record, 'TraceId': OTHER}, {**record, 'DownstreamStatus': 401}):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                check.gateway_log(json.dumps(candidate), TRACE)

    def test_gateway_rejects_path_client_body_and_all_header_fields(self):
        for field in ('RequestPath', 'RequestAddr', 'RequestHost', 'ClientAddr', 'ClientHost', 'RequestContent',
                      'request_Authorization', 'request_Cookie', 'response_Set-Cookie'):
            record = {'TraceId': TRACE, 'DownstreamStatus': 200, field: 'sensitive'}
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, 'unapproved'):
                check.gateway_log(json.dumps(record), TRACE)

    def test_redirect_handler_never_constructs_followup_request(self):
        self.assertIsNone(check.NoRedirect().redirect_request(None, None, 302, 'found', {}, 'https://foreign.example/token'))


if __name__ == '__main__':
    unittest.main()
