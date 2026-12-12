"""Correlation proof rejects unrelated traces, records and unstructured logs."""
import base64
import json
import unittest
from unittest.mock import patch

import check_telemetry

TRACE = '1234567890abcdef1234567890abcdef'
OTHER = 'abcdef1234567890abcdef1234567890'
CORRELATION = 'probe-1234-correlation'


def logs(*lines, status='success'):
    return {'status': status, 'data': {'result': [{'stream': {'service_name': 'oficina-api'},
        'values': [[str(i), line] for i, line in enumerate(lines)]}]}}


class TelemetryCorrelationTest(unittest.TestCase):
    def test_matching_trace_accepts_hex_and_base64_but_requires_api_service(self):
        for value in (TRACE, TRACE.upper(), base64.b64encode(bytes.fromhex(TRACE)).decode()):
            with self.subTest(value=value):
                self.assertTrue(check_telemetry.matching_trace({'resourceSpans': [{'service': 'oficina-api',
                    'spans': [{'traceId': value}]}]}, TRACE))
        self.assertFalse(check_telemetry.matching_trace({'spans': [{'traceId': TRACE}], 'service': 'unrelated'}, TRACE))

    def test_unrelated_or_malformed_trace_id_cannot_prove_request(self):
        for value in (OTHER, 'invalid base64!', '', None):
            with self.subTest(value=value):
                self.assertFalse(check_telemetry.matching_trace({'service': 'oficina-api', 'trace_id': value}, TRACE))

    def test_structured_and_double_encoded_json_records_accept_both_ids(self):
        record = {'trace.id': TRACE, 'correlation_id': CORRELATION, 'message': 'request completed'}
        for line in (json.dumps(record), json.dumps(json.dumps(record))):
            with self.subTest(line=line):
                self.assertTrue(check_telemetry.matching_log(logs(line), TRACE, CORRELATION))

    def test_both_ids_must_appear_in_the_same_record(self):
        self.assertFalse(check_telemetry.matching_log(logs(json.dumps({'trace.id': TRACE}),
            json.dumps({'correlation_id': CORRELATION})), TRACE, CORRELATION))
        for record in ({'trace.id': OTHER, 'correlation_id': CORRELATION},
                       {'trace.id': TRACE, 'correlation_id': 'other-correlation'}):
            with self.subTest(record=record):
                self.assertFalse(check_telemetry.matching_log(logs(json.dumps(record)), TRACE, CORRELATION))

    def test_plain_text_json_scalars_empty_and_error_results_cannot_prove_log(self):
        text = TRACE + ' ' + CORRELATION
        for line in (text, json.dumps(text), json.dumps([TRACE, CORRELATION]), 'null', '{}'):
            with self.subTest(line=line):
                self.assertFalse(check_telemetry.matching_log(logs(line), TRACE, CORRELATION))
        self.assertFalse(check_telemetry.matching_log(logs(), TRACE, CORRELATION))
        self.assertFalse(check_telemetry.matching_log(logs(json.dumps({'trace.id': TRACE, 'correlation_id': CORRELATION}), status='error'), TRACE, CORRELATION))

    def test_correlate_stops_before_loki_if_tempo_trace_is_unrelated(self):
        with patch.object(check_telemetry, 'read', return_value={'service': 'oficina-api', 'traceId': OTHER}) as read:
            with self.assertRaisesRegex(ValueError, 'trace not found'):
                check_telemetry.correlate('http://tempo', 'http://loki', TRACE, CORRELATION, 100000000000)
            read.assert_called_once_with('http://tempo/api/traces/' + TRACE)

    def test_correlate_rejects_log_matching_only_one_id(self):
        with patch.object(check_telemetry, 'read', side_effect=[{'service': 'oficina-api', 'traceId': TRACE},
                logs(json.dumps({'trace.id': TRACE, 'correlation_id': 'unrelated'}))]):
            with self.assertRaisesRegex(ValueError, 'both trace and correlation'):
                check_telemetry.correlate('http://tempo', 'http://loki', TRACE, CORRELATION, 100000000000)


class GrafanaDatasourceTest(unittest.TestCase):
    def sources(self):
        return {'prometheus': {'url': 'http://prometheus:9090'},
            'loki': {'url': 'http://loki:3100', 'jsonData': {'derivedFields': [
                {'datasourceUid': 'tempo', 'url': '${__value.raw}'}]}},
            'tempo': {'url': 'http://tempo:3200', 'jsonData': {'tracesToLogsV2': {'datasourceUid': 'loki'}}}}

    def check(self, sources):
        with patch.object(check_telemetry, 'read', side_effect=lambda url: sources[url.rsplit('/', 1)[1]]):
            return check_telemetry.check_datasources('http://127.0.0.1:1234')

    def test_runtime_grafana_keeps_expanded_single_dollar_link(self):
        self.check(self.sources())

    def test_empty_link_from_provisioning_expansion_is_rejected(self):
        for value in ('', '$${__value.raw}', 'http://foreign-service'):
            sources = self.sources()
            sources['loki']['jsonData']['derivedFields'][0]['url'] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, 'trace link'):
                self.check(sources)

    def test_foreign_endpoint_and_wrong_reverse_link_rejected(self):
        sources = self.sources()
        sources['tempo']['url'] = 'http://outside:3200'
        with self.assertRaisesRegex(ValueError, 'endpoints differ'):
            self.check(sources)
        sources = self.sources()
        sources['tempo']['jsonData']['tracesToLogsV2']['datasourceUid'] = 'foreign'
        with self.assertRaisesRegex(ValueError, 'Tempo-to-Loki'):
            self.check(sources)


if __name__ == '__main__':
    unittest.main()
