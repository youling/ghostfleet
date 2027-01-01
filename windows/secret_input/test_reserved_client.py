"""Offline only. Empty executable and config fixtures, create is always mocked."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import shutil
import sys
import unittest
from unittest.mock import Mock, patch

import adapter
import client
import panel_receipt as panel
import reserved_client as rc
import test_adapter


class LaunchTests(unittest.TestCase):
    def setUp(self):
        self.a = a = test_adapter.AdapterTests()
        a.setUp()
        self.addCleanup(a.doCleanups)
        self.slot = panel.Slot("demo-v1", "unit", "v1", "test", "scope", "demo",
                               "input", "cluster-a", "watch", "viewer")
        self.row = panel.reserve(self.slot)
        self.plan = {k: v for k, v in vars(self.slot).items() if k not in ("observer", "reader")}
        self.plan["request_id"] = self.row.request_id
        self.path = a.root / "reservation.json"
        self.path.write_text(json.dumps(self.plan))
        self.files = [a.spec, a.exe, self.path, Path(sys.executable)]
        for module in (adapter, client, rc):
            path = a.root / Path(module.__file__).name
            shutil.copyfile(module.__file__, path)
            self.enterContext(patch.object(module, "__file__", str(path)))
            self.files.append(path)
        self.enterContext(patch.object(client, "PROFILE", a.root / "receiver.json"))
        self.install(True)
        self.collect = Mock(return_value=a.data)

    def install(self, synthetic):
        pins = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in self.files}
        cfg = dict(target="demo-v1", synthetic=synthetic, files=pins,
                   argv=[sys.executable, "-I", "-B", adapter.__file__])
        client.PROFILE.write_text(json.dumps(cfg))

    def send(self):
        return rc.submit(self.plan, self.collect, synthetic=True)

    def test_local_success_and_response_loss(self):
        rid = self.row.request_id
        self.a.run_cmd.return_value.stdout = json.dumps(
            dict(request_id=rid, state="ACCEPTED")).encode()
        with patch.object(rc.uuid, "uuid4", side_effect=AssertionError) as generate:
            self.assertEqual(self.send(), dict(request_id=rid, state="UNKNOWN"))
        generate.assert_not_called()
        self.assertEqual(self.a.run_cmd.call_args.args[0][-2:], ["submit", rid])
        self.assertEqual(self.a.run_cmd.call_args.kwargs["input"], self.a.data)
        self.send()
        self.collect.assert_called_once_with()
        self.a.run_cmd.assert_called_once()

    def test_reservation_mismatch_before_input(self):
        for key in self.plan:
            result = rc.submit(dict(self.plan, **{key: "other"}), self.collect, synthetic=True)
            self.assertEqual(result, {"state": "UNKNOWN"})
        rc.submit(self.plan, self.collect, synthetic=False)
        self.path.write_text("{}")
        self.send()
        self.collect.assert_not_called()
        self.a.run_cmd.assert_not_called()

    def test_race_and_lost_response(self):
        self.a.run_cmd.side_effect = TimeoutError
        with ThreadPoolExecutor(4) as pool:
            results = list(pool.map(lambda _: self.send(), range(6)))
        self.assertEqual(results, [dict(request_id=self.row.request_id, state="UNKNOWN")]*6)
        self.collect.assert_called_once_with()
        self.a.run_cmd.assert_called_once()

    def test_changes_during_input(self):
        def collect():
            self.path.write_text("{}")
            return self.a.data
        self.collect.side_effect = collect
        self.send()
        self.collect.assert_called_once_with()
        self.a.run_cmd.assert_not_called()

    def test_cancel_consumes_attempt(self):
        self.collect.side_effect = KeyboardInterrupt
        self.send()
        self.send()
        self.collect.assert_called_once_with()
        self.a.run_cmd.assert_not_called()

    def test_single_json_mock_only(self):
        # Exercise the standard byte contract with both transport and API simulated.
        self.install(False)
        def collect():
            data = client.material("prompt")
            return json.dumps(dict(source="fixture", sample=data.decode())).encode()
        payload = json.dumps(dict(source="fixture", sample="example")).encode()
        def exchange(profile, action, rid, data):
            self.assertEqual(data, payload)
            return adapter.handle(action, rid, data)
        with (patch.object(client, "exchange", side_effect=exchange) as mock,
              patch.object(sys.stdin, "isatty", return_value=True),
              patch.object(sys.stderr, "isatty", return_value=True),
              patch.object(client.getpass, "getpass", return_value="example") as prompt):
            result = rc.submit(self.plan, collect, synthetic=False)
        prompt.assert_called_once()
        self.assertEqual(mock.call_args.args[-1], payload)
        mock.assert_called_once()
        self.a.run_cmd.assert_called_once()
        manifest = json.loads(self.a.run_cmd.call_args.kwargs["input"])
        self.assertEqual(manifest["metadata"]["labels"]["request"], self.row.request_id)
        self.assertEqual(result, dict(request_id=self.row.request_id, state="UNKNOWN"))
