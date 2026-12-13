"""Pure state tests: synthetic fault recovery must not counterfeit counter resets or empty cache."""
import unittest

from alert_canary_metrics import State


class CanaryMetricsStateTest(unittest.TestCase):
    def test_recovery_clears_fault_gauges_without_decreasing_counters(self):
        state = State()
        self.assertEqual('healthy', state.phase)
        self.assertEqual(0, state.counter)
        state.change('faults')
        self.assertEqual(1, state.counter)
        self.assertIn('oficina_observabilidade_consulta_sucesso 0\n', state.metrics())
        self.assertIn('status="EM_EXECUCAO"} 86401\n', state.metrics())
        state.change('recovered')
        self.assertEqual(1, state.counter)
        self.assertIn('oficina_observabilidade_consulta_sucesso 1\n', state.metrics())
        self.assertIn('status="EM_EXECUCAO"} 0\n', state.metrics())
        self.assertIn('operacao="abertura"} 1\n', state.metrics())
        self.assertIn('integracao="jwks",resultado="erro"} 1\n', state.metrics())

    def test_fault_replay_is_idempotent_and_new_fault_episode_increments_once(self):
        state = State()
        state.change('faults'); state.change('faults')
        self.assertEqual(1, state.counter)
        state.change('down'); state.change('healthy')
        self.assertEqual(1, state.counter)
        state.change('faults')
        self.assertEqual(2, state.counter)

    def test_failed_sql_snapshot_retains_nonzero_cached_duration_evidence(self):
        state = State()
        state.change('faults')
        metrics = state.metrics()
        self.assertIn('oficina_observabilidade_consulta_sucesso 0\n', metrics)
        self.assertIn('oficina_os_tempo_status_seconds_sum{status="EM_EXECUCAO"} 500\n', metrics)
        self.assertIn('oficina_os_tempo_status_seconds_count{status="EM_EXECUCAO"} 3\n', metrics)

    def test_unknown_control_phase_does_not_change_state_or_counter(self):
        state = State()
        state.change('faults')
        before = state.metrics()
        with self.assertRaises(ValueError): state.change('unexpected-private-control')
        self.assertEqual('faults', state.phase)
        self.assertEqual(before, state.metrics())


if __name__ == '__main__':
    unittest.main()
