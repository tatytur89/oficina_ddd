"""Offline rejection gates for live resource samples and effective RBAC."""
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import check_resources as check


def series(values=('0', '0')):
    return [{'metric': {'node': node}, 'value': [0, value]} for node, value in zip(check.NODES, values)]


class ResourceRuntimeTest(unittest.TestCase):
    def test_zero_allowed_for_cpu_but_not_positive_memory(self):
        check.validate_nodes(series())
        check.validate_nodes(series(('1', '2')), positive=True)
        with self.assertRaises(ValueError):
            check.validate_nodes(series(), positive=True)

    def test_duplicate_missing_and_foreign_nodes_are_rejected(self):
        duplicate = series(); duplicate[1]['metric']['node'] = check.NODES[0]
        foreign = series(); foreign[1]['metric']['node'] = 'foreign'
        for candidate in (duplicate, foreign, series()[:1], series() + series()[:1]):
            with self.subTest(candidate=candidate), self.assertRaises(ValueError):
                check.validate_nodes(candidate)

    def test_nan_infinite_and_negative_samples_are_rejected(self):
        for value in ('NaN', 'inf', '-inf', '-0.1'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                check.validate_nodes(series((value, '1')))

    def permissions(self, override=None):
        commands = []
        def run(command, **kwargs):
            commands.append(command)
            allowed = any('nodes/' + node in command for node in check.NODES)
            answer = 'yes' if allowed else 'no'
            code = 0 if allowed else 1
            if override:
                code, answer = override(command, code, answer)
            return SimpleNamespace(returncode=code, stdout=answer)
        with patch.object(check.subprocess, 'run', side_effect=run):
            check.validate_permissions(['kubectl', '--context', 'explicit'])
        return commands

    def test_effective_permissions_only_allow_owned_metrics_and_deny_other_paths(self):
        commands = self.permissions()
        self.assertEqual(6, len(commands))
        subject = '--as=system:serviceaccount:' + check.NS + ':prometheus'
        self.assertTrue(all(subject in command for command in commands))
        self.assertEqual(2, sum(any('nodes/' + node in command for node in check.NODES) for command in commands))
        for target in ('nodes/foreign-node', '--subresource=proxy', 'secrets', '--subresource=exec'):
            self.assertTrue(any(target in command for command in commands), target)

    def test_accidental_broad_allow_and_denied_owned_metrics_fail_closed(self):
        for broad in (True, False):
            def override(command, code, answer):
                if broad and answer == 'no': return 0, 'yes'
                if not broad and answer == 'yes': return 1, 'no'
                return code, answer
            with self.subTest(broad=broad), self.assertRaises(ValueError):
                self.permissions(override)

    def test_permission_command_errors_or_ambiguous_output_are_not_denials(self):
        for code, answer in ((2, 'no'), (127, ''), (0, 'warning: yes'), (1, '')):
            with self.subTest(code=code, answer=answer), self.assertRaises(ValueError):
                self.permissions(lambda command, old_code, old_answer: (code, answer))


if __name__ == '__main__':
    unittest.main()
