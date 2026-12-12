"""Runtime negative gates and owned child cleanup, entirely offline."""
import json
import subprocess
import unittest
from unittest.mock import MagicMock, patch

import check_metrics


def pod(name, ready=True, deleting=False):
    return {'metadata': dict(name=name, **({'deletionTimestamp': 'now'} if deleting else {})),
            'status': {'phase': 'Running', 'conditions': [{'type': 'Ready', 'status': 'True' if ready else 'False'}]}}


class RuntimeMetricsTest(unittest.TestCase):
    def test_missing_ready_replica_rejected_before_http(self):
        for pods in ([pod('api-a')], [pod('api-a'), pod('api-b', ready=False)],
                     [pod('api-a'), pod('api-b', deleting=True)]):
            with self.subTest(pods=pods), patch.object(check_metrics.subprocess, 'check_output', return_value=json.dumps({'items': pods})), patch.object(check_metrics, 'read') as read:
                with self.assertRaisesRegex(ValueError, 'two ready'):
                    check_metrics.check(['kubectl'], 'http://127.0.0.1:1000', 'http://127.0.0.1:1001')
                read.assert_not_called()

    def test_scrape_missing_or_extra_replica_is_rejected(self):
        for names in (['api-a'], ['api-a', 'api-b', 'foreign'], ['api-a', 'api-b', 'api-b']):
            up = {'status': 'success', 'data': {'result': [{'metric': {'pod': name}, 'value': [0, '1']} for name in names]}}
            with self.subTest(names=names), patch.object(check_metrics.subprocess, 'check_output', return_value=json.dumps({'items': [pod('api-a'), pod('api-b')]})), patch.object(check_metrics, 'read', return_value=up):
                with self.assertRaisesRegex(ValueError, 'Scraped replicas differ'):
                    check_metrics.check(['kubectl'], 'http://127.0.0.1:1000', 'http://127.0.0.1:1001')

    def test_owned_forward_terminated_when_check_raises(self):
        child = MagicMock()
        with patch.object(check_metrics.subprocess, 'Popen', return_value=child) as popen:
            with self.assertRaisesRegex(ValueError, 'failed gate'):
                with check_metrics.forward(['kubectl', '--context', 'test'], 'prometheus', 9090) as url:
                    self.assertTrue(url.startswith('http://127.0.0.1:'))
                    raise ValueError('failed gate')
        child.terminate.assert_called_once()
        child.wait.assert_called_once_with(timeout=5)
        child.kill.assert_not_called()
        self.assertIn('--address=127.0.0.1', popen.call_args.args[0])

    def test_stuck_forward_is_killed_and_reaped(self):
        child = MagicMock()
        child.wait.side_effect = [subprocess.TimeoutExpired('port-forward', 5), 0]
        with patch.object(check_metrics.subprocess, 'Popen', return_value=child):
            with check_metrics.forward(['kubectl'], 'grafana', 3000):
                pass
        child.terminate.assert_called_once()
        child.kill.assert_called_once()
        self.assertEqual(2, child.wait.call_count)


if __name__ == '__main__':
    unittest.main()
