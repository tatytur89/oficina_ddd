import copy
import importlib.util
from pathlib import Path
import unittest


SPEC = importlib.util.spec_from_file_location("render_cloud_binding", Path(__file__).resolve().parents[1] / "render_cloud_binding.py")
binding = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(binding)


def outputs(environment="dev"):
    return {key: {"value": value, "type": "string", "sensitive": False} for key, value in {
        "environment": environment, "vpc_id": "vpc-0123456789abcdef0",
        "target_group_arn": "arn:aws:elasticloadbalancing:us-east-1:123456789012:targetgroup/oficina-" + environment + "-api/0123456789abcdef",
    }.items()}


class CloudBindingTest(unittest.TestCase):
    def test_matching_environment_renders_only_ip_service_binding(self):
        for environment in ("dev", "prod"):
            result = binding.render(outputs(environment), environment, "oficina-" + environment)
            self.assertEqual(result["metadata"]["namespace"], "oficina-" + environment)
            self.assertEqual(result["spec"]["serviceRef"], {"name": "oficina-api", "port": 8080})
            self.assertEqual(result["spec"]["targetType"], "ip")
            self.assertEqual(set(result["spec"]), {"targetGroupARN", "targetType", "vpcID", "serviceRef"})

    def test_cross_environment_namespace_and_output_rejected(self):
        for namespace in ("default", "oficina-fase3", "oficina-prod", "oficina-dev/other", "Oficina-dev"):
            with self.assertRaises(ValueError):
                binding.render(outputs(), "dev", namespace)
        with self.assertRaises(ValueError):
            binding.render(outputs("prod"), "dev", "oficina-dev")

    def test_foreign_target_group_environment_rejected(self):
        value = outputs()
        value["target_group_arn"]["value"] = outputs("prod")["target_group_arn"]["value"]
        with self.assertRaises(ValueError):
            binding.render(value, "dev", "oficina-dev")

    def test_malformed_target_group_and_vpc_rejected(self):
        for arn in ("arn:aws:lambda:us-east-1:123456789012:function:test", "not-an-arn",
                    outputs()["target_group_arn"]["value"] + "/extra",
                    outputs()["target_group_arn"]["value"].replace("123456789012", "123")):
            value = outputs()
            value["target_group_arn"]["value"] = arn
            with self.assertRaises(ValueError):
                binding.render(value, "dev", "oficina-dev")
        value = outputs()
        value["vpc_id"]["value"] = "vpc-invalid"
        with self.assertRaises(ValueError):
            binding.render(value, "dev", "oficina-dev")

    def test_sensitive_missing_or_wrong_shape_rejected(self):
        for name in outputs():
            for mutation in ({"sensitive": True}, {"type": "number"}, {"value": None}):
                value = copy.deepcopy(outputs())
                value[name].update(mutation)
                with self.assertRaises(ValueError):
                    binding.render(value, "dev", "oficina-dev")
        with self.assertRaises(ValueError):
            binding.render({}, "dev", "oficina-dev")
        with self.assertRaises(ValueError):
            binding.unique_object([("environment", 1), ("environment", 2)])


if __name__ == "__main__":
    unittest.main()
