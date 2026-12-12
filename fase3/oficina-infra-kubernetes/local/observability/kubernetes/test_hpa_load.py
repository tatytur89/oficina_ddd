"""Offline safety contracts for bounded GET-only HPA observation."""
import copy
import json
import unittest
from unittest.mock import MagicMock, patch

import check_hpa_load as load


def hpa():
    return {'metadata': {'labels': dict(load.LABELS)}, 'spec': {'minReplicas': 2, 'maxReplicas': 5,
        'scaleTargetRef': {'apiVersion': 'apps/v1', 'kind': 'Deployment', 'name': 'oficina-api'},
        'metrics': [{'type': 'Resource', 'resource': {'name': 'cpu', 'target': {'type': 'Utilization', 'averageUtilization': 70}}}]}}


def state():
    return dict(desired=2, hpa_current=2, replicas=2, ready=2, updated=2,
                generation=3, observed_generation=3, cpu_percent=10)


class HpaLoadTest(unittest.TestCase):
    def test_hpa_requires_owned_exact_cpu_target_and_bounds(self):
        load.validate_hpa(hpa())
        for change in ('ownership', 'target', 'min', 'max', 'metric'):
            value = hpa()
            if change == 'ownership': value['metadata']['labels'] = {}
            elif change == 'target': value['spec']['scaleTargetRef']['name'] = 'other'
            elif change == 'min': value['spec']['minReplicas'] = 1
            elif change == 'max': value['spec']['maxReplicas'] = 6
            else: value['spec']['metrics'][0]['resource']['name'] = 'memory'
            with self.subTest(change=change), self.assertRaises(ValueError):
                load.validate_hpa(value)

    def test_baseline_requires_all_replicas_current_generation_and_idle_cpu(self):
        self.assertTrue(load.baseline_ready(state()))
        for field in ('desired', 'hpa_current', 'replicas', 'ready', 'updated', 'observed_generation', 'cpu_percent'):
            candidate = state()
            candidate[field] = 70 if field == 'cpu_percent' else 1
            with self.subTest(field=field): self.assertFalse(load.baseline_ready(candidate))

    def test_scale_out_requires_controller_and_ready_replicas(self):
        self.assertTrue(load.scaled_out(dict(state(), desired=3, ready=3, hpa_current=3)))
        for field in ('desired', 'ready', 'hpa_current'):
            candidate = dict(state(), desired=3, ready=3, hpa_current=3)
            candidate[field] = 2
            self.assertFalse(load.scaled_out(candidate), field)

    def test_gateway_requires_control_plane_loopback_exact_port(self):
        node = {'Config': {'Labels': {'io.x-k8s.kind.role': 'control-plane'}},
                'NetworkSettings': {'Ports': {'80/tcp': [{'HostIp': '127.0.0.1', 'HostPort': '8091'}]}}}
        load.validate_gateway([node], 8091)
        for host, port, role in [('0.0.0.0', '8091', 'control-plane'), ('127.0.0.1', '80', 'control-plane'), ('127.0.0.1', '8091', 'worker')]:
            candidate = copy.deepcopy(node)
            candidate['Config']['Labels']['io.x-k8s.kind.role'] = role
            candidate['NetworkSettings']['Ports']['80/tcp'][0] = {'HostIp': host, 'HostPort': port}
            with self.subTest(host=host, port=port, role=role), self.assertRaises(ValueError):
                load.validate_gateway([candidate], 8091)

    def request(self, code=200, body=b'{"status":"success","private":"discard-me"}'):
        traffic = load.Traffic(8091, 1)
        connection = MagicMock()
        response = connection.getresponse.return_value
        response.status = code
        response.read.return_value = body
        traffic.slots.acquire()
        with patch.object(load.http.client, 'HTTPConnection', return_value=connection) as constructor:
            traffic.request()
        constructor.assert_called_once_with('127.0.0.1', 8091, timeout=2)
        connection.request.assert_called_once_with('GET', '/api/v1/info', headers={'Host': 'oficina-fase3.local'})
        response.read.assert_called_once_with(65537)
        self.assertNotIn('discard-me', json.dumps(traffic.snapshot()))
        self.assertTrue(traffic.slots.acquire(blocking=False))
        traffic.slots.release()
        traffic.close()
        connection.close.assert_called()
        return traffic.snapshot()

    def test_request_is_bounded_get_only_and_retains_no_response_data(self):
        self.assertEqual(1, self.request()['successful_requests'])

    def test_redirects_non200_invalid_and_oversized_responses_are_errors(self):
        for code, body in [(302, b'{"status":"success"}'), (500, b'private'),
                           (200, b'invalid JSON'), (200, b'x' * 65537)]:
            with self.subTest(code=code, size=len(body)):
                result = self.request(code, body)
                self.assertEqual(1, result['errors'])
                self.assertEqual(0, result['successful_requests'])

    def test_sample_failure_closes_traffic_and_signals_workers(self):
        traffic = load.Traffic(8091, 1)
        with patch.object(load, 'ThreadPoolExecutor') as pool:
            with self.assertRaisesRegex(ValueError, 'identity changed'):
                load.run_load(traffic, 1, 10, 10, MagicMock(side_effect=ValueError('identity changed')))
            pool.return_value.__enter__.return_value.submit.assert_not_called()
        self.assertTrue(traffic.stopped.is_set())

    def test_executor_submit_failure_releases_acquired_slot(self):
        traffic = load.Traffic(8091, 1)
        with patch.object(load, 'ThreadPoolExecutor') as pool:
            pool.return_value.__enter__.return_value.submit.side_effect = RuntimeError('executor stopped')
            with self.assertRaisesRegex(RuntimeError, 'executor stopped'):
                load.run_load(traffic, 1, 10, 10, lambda phase: None)
        self.assertTrue(traffic.stopped.is_set())
        self.assertTrue(traffic.slots.acquire(blocking=False))
        traffic.slots.release()

    def test_one_global_rate_budget_without_catchup_bursts(self):
        traffic = load.Traffic(8091, 4)
        clock = [0.0]
        submitted = []
        def wait(seconds):
            clock[0] += max(seconds, 0.0001)
        def submit(function):
            submitted.append(clock[0])
            traffic.slots.release()  # Offline completed work, no network.
        def sample(phase):
            if clock[0] == 0: clock[0] += .4  # A slow sample cannot create catch-up requests.
        with patch.object(load.time, 'monotonic', side_effect=lambda: clock[0]), patch.object(load.time, 'sleep', side_effect=wait), patch.object(load, 'ThreadPoolExecutor') as pool:
            pool.return_value.__enter__.return_value.submit.side_effect = submit
            load.run_load(traffic, 4, 10, 1, sample)
        self.assertGreater(len(submitted), 0)
        self.assertLessEqual(len(submitted), 10)
        self.assertTrue(all(b - a >= .0999 for a, b in zip(submitted, submitted[1:])), submitted)
        self.assertTrue(traffic.stopped.is_set())


    def test_high_rate_global_rolling_budget_bounds_batches_and_has_no_delayed_catchup(self):
        for workers, rps in ((4, 400), (16, 400), (24, 500)):
            with self.subTest(workers=workers, rps=rps):
                traffic = load.Traffic(8091, workers)
                clock = [0.0]
                submissions = []
                resumed_at = []
                def sleep(seconds):
                    clock[0] += max(seconds, .00001)
                def submit(function):
                    submissions.append(clock[0])
                    traffic.slots.release()
                def sample(phase):
                    if clock[0] >= 5:
                        clock[0] += 1.4  # Simulate a slow kubectl sample across a full budget window.
                        resumed_at.append(clock[0])
                with patch.object(load.time, 'monotonic', side_effect=lambda: clock[0]), patch.object(load.time, 'sleep', side_effect=sleep), patch.object(load, 'ThreadPoolExecutor') as pool:
                    pool.return_value.__enter__.return_value.submit.side_effect = submit
                    load.run_load(traffic, workers, rps, 7, sample)
                self.assertGreater(len(submissions), rps)
                self.assertTrue(resumed_at)
                # Every possible trailing rolling window is bounded, independently of worker count.
                for end in submissions:
                    self.assertLessEqual(sum(end - 1 < stamp <= end for stamp in submissions), rps)
                batches = {stamp: submissions.count(stamp) for stamp in set(submissions)}
                self.assertLessEqual(max(batches.values()), workers)
                resumed = resumed_at[0]
                batch = min(workers, max(1, int(rps * .05)))
                self.assertLessEqual(sum(resumed <= stamp < resumed + batch / rps - .000001 for stamp in submissions), batch)
                self.assertTrue(traffic.stopped.is_set())


if __name__ == '__main__':
    unittest.main()
