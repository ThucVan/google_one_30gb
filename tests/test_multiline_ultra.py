import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import multiline_ultra as mu

BASE = "g1.30gb"
GMAIL = "g1.workspace_addon"
ULTRA = "g1.ai.pro"


def phase(micros, period="P1M"):
    return {"micros": str(micros), "period": period, "cycles": 1, "formatted": str(micros)}


def offer(product, offer_id, token, phases):
    return {"product": product, "id": offer_id, "token": token, "phases": phases}


def purchase(products, token, when=100):
    return {
        "products": list(products),
        "purchaseToken": token,
        "purchaseTime": when,
        "purchaseState": 1,
    }


def state_for(stage, products, token):
    state = mu.StateStore.empty()
    state.update({
        "last_stage": stage,
        "products": list(products),
        "latest_token": token,
        "offer_tokens": {BASE: "base-offer", GMAIL: "gmail-offer", ULTRA: "ultra-offer"},
    })
    return state


def build_message(stage, offers, state):
    try:
        return mu.build_launch_message(stage, offers, state)
    except (TypeError, mu.OfferSelectionError) as exc:
        raise AssertionError("build_launch_message rejected the fixed Plan A input: %s" % exc) from exc


class FakeBridge:
    def __init__(self, offers):
        self.offers = list(offers)
        self.stages = []
        self.queries = []

    def query(self, products):
        self.queries.append(list(products))
        return list(self.offers)

    def launch(self, message):
        self.stages.append(message["stage"])
        return {"code": 0, "message": ""}

    def verify(self):
        if not self.stages:
            return []
        shapes = {
            mu.STAGE_INITIAL: ([BASE, GMAIL], "p0"),
            mu.STAGE_ADD_ULTRA: ([BASE, ULTRA], "p1"),
            mu.STAGE_STRIP_BASE: ([ULTRA], "p2"),
        }
        products, token = shapes[self.stages[-1]]
        return [purchase(products, token, 100 + len(self.stages))]


class FakeDevice:
    MODULE_REMOTE = "/data/local/tmp/module_910.apk"

    def __init__(self):
        self.default_installs = 0
        self.pushes = []

    def ensure_module_apk(self):
        self.default_installs += 1

    def sh(self, *args, **kwargs):
        self.pushes.append((args, kwargs))
        return ""


class DeferredFakeBridge(FakeBridge):
    def verify(self):
        if not self.stages:
            return []
        if self.stages[-1] == mu.STAGE_STRIP_BASE:
            return [purchase([BASE, ULTRA], "p1", 200)]
        return super().verify()


class PlanATests(unittest.TestCase):
    def setUp(self):
        self.offers = [
            offer(BASE, "regular", "base-regular", [phase(890000)]),
            offer(GMAIL, "regular", "gmail-regular", [phase(2000000)]),
            offer(ULTRA, "regular", "ultra-regular", [phase(199990000)]),
        ]

    def test_initial_builds_30gb_and_gmail_order(self):
        message = build_message(mu.STAGE_INITIAL, self.offers, mu.StateStore.empty())
        self.assertEqual(message["oldToken"], "")
        self.assertEqual(message["items"], [
            {"product": BASE, "offerToken": "base-regular", "keep": False},
            {"product": GMAIL, "offerToken": "gmail-regular", "keep": False},
        ])
        self.assertEqual(message["expectedProducts"], [BASE, GMAIL])

    def test_add_ultra_keeps_30gb_and_replaces_gmail(self):
        state = state_for(mu.STAGE_INITIAL, [BASE, GMAIL], "p0")
        message = build_message(mu.STAGE_ADD_ULTRA, self.offers, state)
        self.assertEqual(message["oldToken"], "p0")
        self.assertEqual(message["items"], [
            {"product": BASE, "offerToken": "base-offer", "keep": True},
            {"product": ULTRA, "offerToken": "ultra-regular", "keep": False,
             "replaceFrom": GMAIL, "replacementMode": 3},
        ])
        self.assertNotIn("replacementMode", message)

    def test_strip_base_and_auto_leave_only_ultra(self):
        state = state_for(mu.STAGE_ADD_ULTRA, [BASE, ULTRA], "p1")
        message = build_message(mu.STAGE_STRIP_BASE, self.offers, state)
        self.assertEqual(message["oldToken"], "p1")
        self.assertEqual(message["items"], [
            {"product": ULTRA, "offerToken": "", "keep": True},
        ])
        self.assertNotIn("replacementMode", message)
        self.assertEqual(message["expectedProducts"], [ULTRA])
        self.assertEqual(
            mu.auto_stages(),
            [mu.STAGE_INITIAL, mu.STAGE_ADD_ULTRA, mu.STAGE_STRIP_BASE],
        )
        self.assertEqual(
            mu.auto_stages({"last_stage": mu.STAGE_INITIAL}),
            [mu.STAGE_ADD_ULTRA, mu.STAGE_STRIP_BASE],
        )
        self.assertEqual(
            mu.auto_stages({"last_stage": mu.STAGE_ADD_ULTRA}),
            [mu.STAGE_STRIP_BASE],
        )
        self.assertEqual(mu.auto_stages({"last_stage": mu.STAGE_STRIP_BASE}), [])

    def test_invalid_resume_state_stops_before_query(self):
        bridge = FakeBridge(self.offers)
        with tempfile.TemporaryDirectory() as tmp:
            store = mu.StateStore(Path(tmp) / "state.json")
            store.save(state_for(mu.STAGE_INITIAL, [BASE, GMAIL], "p0"))
            try:
                controller = mu.StageController(bridge, store, confirm=lambda _message, _completed=None: True)
            except TypeError as exc:
                self.fail("StageController must use the fixed Plan A signature: %s" % exc)
            with self.assertRaises(mu.StateError):
                controller.run(mu.STAGE_STRIP_BASE)
            self.assertEqual(bridge.queries, [])
            self.assertEqual(bridge.stages, [])

    def test_unverified_deferred_change_is_not_marked_complete(self):
        bridge = DeferredFakeBridge(self.offers)
        with tempfile.TemporaryDirectory() as tmp:
            store = mu.StateStore(Path(tmp) / "state.json")
            store.save(state_for(mu.STAGE_ADD_ULTRA, [BASE, ULTRA], "p1"))
            controller = mu.StageController(bridge, store, confirm=lambda _message, _completed=None: True)
            with self.assertRaises(mu.StateError):
                controller.run(mu.STAGE_STRIP_BASE)
            self.assertEqual(store.load()["last_stage"], mu.STAGE_ADD_ULTRA)

    def test_controller_rejects_stale_token_and_account_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = mu.StateStore(Path(tmp) / "stale.json")
            store.save(state_for(mu.STAGE_ADD_ULTRA, [BASE, ULTRA], "stale-token"))
            bridge = FakeBridge(self.offers)
            controller = mu.StageController(bridge, store, confirm=lambda _message, _completed=None: True)
            with self.assertRaises(mu.StateError):
                controller.run(mu.STAGE_STRIP_BASE)
            self.assertEqual(bridge.stages, [])

        with tempfile.TemporaryDirectory() as tmp:
            store = mu.StateStore(Path(tmp) / "account.json")
            state = state_for(mu.STAGE_ADD_ULTRA, [BASE, ULTRA], "p1")
            state["account"] = "old@example.com"
            store.save(state)
            bridge = FakeBridge(self.offers)
            bridge.current_account = "new@example.com"
            controller = mu.StageController(bridge, store, confirm=lambda _message, _completed=None: True)
            with self.assertRaises(mu.StateError):
                controller.run(mu.STAGE_STRIP_BASE)
            self.assertEqual(bridge.stages, [])

    def test_manual_confirmed_deferred_new_token_is_accepted(self):
        bridge = FakeBridge(self.offers)

        def verify():
            if bridge.stages:
                return [purchase([BASE, ULTRA], "p2-deferred", 300)]
            return [purchase([BASE, ULTRA], "p1", 200)]

        bridge.verify = verify
        with tempfile.TemporaryDirectory() as tmp:
            store = mu.StateStore(Path(tmp) / "state.json")
            store.save(state_for(mu.STAGE_ADD_ULTRA, [BASE, ULTRA], "p1"))
            controller = mu.StageController(
                bridge, store, confirm=lambda _message, _completed=None: True,
                verify_retries=1, allow_deferred=True,
            )
            controller.run(mu.STAGE_STRIP_BASE)
            saved = store.load()
            self.assertEqual(saved["last_stage"], mu.STAGE_STRIP_BASE)
            self.assertEqual(saved["latest_token"], "p2-deferred")
            self.assertEqual(saved["products"], [BASE, ULTRA])

    def test_strip_base_recovers_from_empty_local_state_when_play_has_combined_order(self):
        bridge = FakeBridge(self.offers)
        bridge.current_account = "thucvan025@gmail.com"
        existing = purchase([BASE, ULTRA], "live-p1", 200)
        existing["account"] = "thucvan025@gmail.com"
        upgraded = purchase([ULTRA], "live-p2", 300)
        upgraded["account"] = "thucvan025@gmail.com"

        def verify():
            return [upgraded] if bridge.stages else [existing]

        bridge.verify = verify
        with tempfile.TemporaryDirectory() as tmp:
            store = mu.StateStore(Path(tmp) / "1.json")
            controller = mu.StageController(
                bridge, store, confirm=lambda _message, _completed=None: True,
                verify_retries=1, allow_deferred=True,
            )
            controller.run(mu.STAGE_STRIP_BASE)
            self.assertEqual(bridge.stages, [mu.STAGE_STRIP_BASE])
            saved = store.load()
            self.assertEqual(saved["last_stage"], mu.STAGE_STRIP_BASE)
            self.assertEqual(saved["latest_token"], "live-p2")
            self.assertEqual(saved["account"], "thucvan025@gmail.com")

    def test_refresh_stage_token_uses_latest_purchase_for_current_account(self):
        refresh = getattr(mu, "refresh_stage_token", None)
        self.assertIsNotNone(refresh, "refresh_stage_token must exist")
        state = state_for(mu.STAGE_ADD_ULTRA, [BASE, ULTRA], "stale-token")
        state["account"] = "current@example.com"
        older = purchase([BASE, ULTRA], "older", 100)
        older["account"] = "current@example.com"
        other = purchase([BASE, ULTRA], "other-account", 400)
        other["account"] = "other@example.com"
        latest = purchase([BASE, ULTRA], "latest", 300)
        latest["account"] = "current@example.com"
        refreshed = refresh(mu.STAGE_STRIP_BASE, state, [older, other, latest], "current@example.com")
        self.assertEqual(refreshed["latest_token"], "latest")
        self.assertEqual(refreshed["account"], "current@example.com")

    def test_cli_is_manual_only_and_rejects_auto_confirm(self):
        self.assertFalse(hasattr(mu.parse_args([]), "auto_confirm"))
        self.assertFalse(hasattr(mu, "auto_confirm"))
        with redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit):
                mu.parse_args(["--auto-confirm"])

    def test_purchase_must_be_new_and_exact_shape(self):
        combined = purchase([BASE, ULTRA], "p1", 200)
        ultra_only = purchase([ULTRA], "p2", 300)
        existing_initial = purchase([BASE, GMAIL], "existing", 100)
        self.assertIsNone(mu.select_stage_purchase([combined], {ULTRA}, "p0"))
        self.assertIsNone(mu.select_stage_purchase(
            [existing_initial], {BASE, GMAIL}, {"existing"},
        ))
        self.assertEqual(
            mu.select_stage_purchase([combined, ultra_only], {ULTRA}, "p1")["purchaseToken"],
            "p2",
        )
        deferred = getattr(mu, "select_deferred_strip_purchase", None)
        self.assertIsNotNone(deferred, "deferred strip-base must accept a confirmed plan change")
        self.assertEqual(deferred([combined], "p1")["purchaseToken"], "p1")
        self.assertEqual(deferred([ultra_only], "p1")["purchaseToken"], "p2")
        deferred_new = purchase([BASE, ULTRA], "p2-deferred", 300)
        self.assertEqual(
            deferred([combined, deferred_new], "p1", {"p1"})["purchaseToken"],
            "p2-deferred",
        )

    def test_library_json_maps_products_and_purchased_state(self):
        parser = getattr(mu, "library_row_to_purchase", None)
        self.assertIsNotNone(parser, "library JSON parser must exist")
        raw = json.dumps({
            "productIds": [BASE, ULTRA],
            "purchaseToken": "db-token",
            "purchaseTime": 123456,
            "purchaseState": 0,
            "orderId": "SOP.test",
        })
        self.assertEqual(parser(raw), {
            "products": [BASE, ULTRA],
            "purchaseToken": "db-token",
            "purchaseTime": 123456,
            "purchaseState": 1,
            "orderId": "SOP.test",
        })
        single = json.dumps({
            "productId": ULTRA,
            "purchaseToken": "single-token",
            "purchaseTime": 123457,
            "purchaseState": 0,
            "orderId": "SOP.single",
        })
        self.assertEqual(parser(single), {
            "products": [ULTRA],
            "purchaseToken": "single-token",
            "purchaseTime": 123457,
            "purchaseState": 1,
            "orderId": "SOP.single",
        })

    def test_checkout_amounts_parse_usd_and_jpy(self):
        parser = getattr(mu, "price_amounts_micros", None)
        self.assertIsNotNone(parser, "checkout price parser must exist")
        self.assertEqual(
            parser("US$2.89/month JP¥420/month"),
            {2890000, 420000000},
        )
        self.assertEqual(
            parser("₫5,519,000/month 5.500.000 ₫"),
            {5519000000000, 5500000000000},
        )

    def test_checkout_validation_accepts_expected_plan_pages(self):
        validator = getattr(mu, "checkout_valid", None)
        self.assertIsNotNone(validator, "checkout validator must exist")
        initial = build_message(mu.STAGE_INITIAL, self.offers, mu.StateStore.empty())
        combined_state = state_for(mu.STAGE_ADD_ULTRA, [BASE, ULTRA], "p1")
        final = build_message(mu.STAGE_STRIP_BASE, self.offers, combined_state)
        self.assertTrue(validator(
            initial,
            "30 GB + Gmail Professional Add On 开始日期：今天 US$2.89/month 订阅",
        ))
        add = build_message(mu.STAGE_ADD_ULTRA, self.offers,
                            state_for(mu.STAGE_INITIAL, [BASE, GMAIL], "p0"))
        self.assertTrue(validator(
            add,
            "30 GB + Google AI Ultra (30 TB) 开始日期：2027年1月3日 US$200.88/month "
            "Gmail Professional Add On 订阅",
        ))
        self.assertTrue(validator(
            final,
            "Google AI Ultra (30 TB) 开始日期：2027年1月3日 US$199.99/month 订阅",
        ))

    def test_checkout_validation_rejects_full_charge_and_duplicate_base(self):
        validator = getattr(mu, "checkout_valid", None)
        self.assertIsNotNone(validator, "checkout validator must exist")
        add = build_message(mu.STAGE_ADD_ULTRA, self.offers,
                            state_for(mu.STAGE_INITIAL, [BASE, GMAIL], "p0"))
        final = build_message(mu.STAGE_STRIP_BASE, self.offers,
                              state_for(mu.STAGE_ADD_ULTRA, [BASE, ULTRA], "p1"))
        self.assertFalse(validator(
            add,
            "30 GB + Google AI Ultra (30 TB) 开始日期：今天 US$200.88/month 订阅",
        ))
        self.assertFalse(validator(
            final,
            "30 GB + Google AI Ultra (30 TB) US$199.99/month 订阅",
        ))

    def test_billing_disconnect_reconnects_and_flushes_pending_commands(self):
        script = mu.FRIDA_JS
        disconnect = script.index("onBillingServiceDisconnected")
        reconnect = script.index('where: "billingReconnect"', disconnect)
        body = script[disconnect:reconnect]
        self.assertIn("setTimeout", body)
        self.assertIn("clientRef.startConnection(stateListener.$new())", body)
        self.assertIn(
            "for (var i = 0; i < pending.length; i++) handle(pending[i]);",
            script,
        )

    def test_frida_event_arriving_before_wait_is_not_lost(self):
        bridge = mu.FridaBridge(timeout=0)
        bridge._on_message({"type": "send", "payload": {"ev": "ready"}}, None)
        try:
            payload = bridge._wait("ready")
        except mu.StateError as exc:
            self.fail("an event received before _wait must not time out: %s" % exc)
        self.assertEqual(payload["ev"], "ready")

    def test_controller_runs_three_stages_and_saves_latest_token(self):
        bridge = FakeBridge(self.offers)
        with tempfile.TemporaryDirectory() as tmp:
            store = mu.StateStore(Path(tmp) / "state.json")
            try:
                controller = mu.StageController(bridge, store, confirm=lambda _message, _completed=None: True)
            except TypeError as exc:
                self.fail("StageController must use the fixed Plan A signature: %s" % exc)
            controller.run_auto()
            self.assertEqual(
                bridge.stages,
                [mu.STAGE_INITIAL, mu.STAGE_ADD_ULTRA, mu.STAGE_STRIP_BASE],
            )
            state = store.load()
            self.assertEqual(state["latest_token"], "p2")
            self.assertEqual(state["products"], [ULTRA])
            self.assertEqual(len(state["history"]), 3)

    def test_completed_add_ultra_is_reconciled_without_relaunch(self):
        bridge = FakeBridge(self.offers)
        bridge.verify = lambda: [purchase([BASE, ULTRA], "p1", 200)]
        with tempfile.TemporaryDirectory() as tmp:
            store = mu.StateStore(Path(tmp) / "state.json")
            state = state_for(mu.STAGE_INITIAL, [BASE, GMAIL], "p0")
            state["history"] = [{
                "stage": mu.STAGE_INITIAL, "purchaseToken": "p0",
                "products": [BASE, GMAIL], "purchaseTime": 100,
            }]
            store.save(state)
            controller = mu.StageController(bridge, store, confirm=lambda _message, _completed=None: True)
            controller.run(mu.STAGE_ADD_ULTRA)
            self.assertEqual(bridge.stages, [])
            saved = store.load()
            self.assertEqual(saved["last_stage"], mu.STAGE_ADD_ULTRA)
            self.assertEqual(saved["latest_token"], "p1")
            self.assertEqual(saved["products"], [BASE, ULTRA])

    def test_existing_initial_order_is_reconciled_without_relaunch(self):
        bridge = FakeBridge(self.offers)
        bridge.current_account = "current@example.com"
        existing = purchase([BASE, GMAIL], "p0", 100)
        existing["account"] = "current@example.com"
        bridge.verify = lambda: [existing]
        with tempfile.TemporaryDirectory() as tmp:
            store = mu.StateStore(Path(tmp) / "state.json")
            controller = mu.StageController(bridge, store, confirm=lambda _message, _completed=None: True)
            controller.run(mu.STAGE_INITIAL)
            self.assertEqual(bridge.stages, [])
            saved = store.load()
            self.assertEqual(saved["last_stage"], mu.STAGE_INITIAL)
            self.assertEqual(saved["latest_token"], "p0")
            self.assertEqual(saved["account"], "current@example.com")

    def test_completed_stage_rejects_older_unrelated_order(self):
        bridge = FakeBridge(self.offers)
        bridge.verify = lambda: [purchase([BASE, ULTRA], "older-ultra", 200)]
        with tempfile.TemporaryDirectory() as tmp:
            store = mu.StateStore(Path(tmp) / "state.json")
            state = state_for(mu.STAGE_INITIAL, [BASE, GMAIL], "p0")
            state["history"] = [{
                "stage": mu.STAGE_INITIAL, "purchaseToken": "p0",
                "products": [BASE, GMAIL], "purchaseTime": 300,
            }]
            store.save(state)
            controller = mu.StageController(bridge, store, confirm=lambda _message, _completed=None: True)
            with self.assertRaises(mu.StateError):
                controller.run(mu.STAGE_ADD_ULTRA)
            self.assertEqual(bridge.stages, [])
            self.assertEqual(store.load()["last_stage"], mu.STAGE_INITIAL)

    def test_billing_module_requires_local_apk_and_pushes_it(self):
        device = FakeDevice()
        with self.assertRaises(mu.StateError):
            mu.ensure_billing_module(device, device.MODULE_REMOTE, "")
        self.assertEqual(device.default_installs, 0)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "module_910.apk"
            source.write_bytes(b"apk")
            mu.ensure_billing_module(device, device.MODULE_REMOTE, str(source))
            self.assertEqual(device.pushes, [
                (("push", str(source), device.MODULE_REMOTE), {"timeout": 120, "check": True}),
            ])
        with self.assertRaises(mu.StateError):
            mu.ensure_billing_module(device, device.MODULE_REMOTE, "missing.apk")

    def test_menu_has_no_automatic_purchase_choices(self):
        import plan_a_menu as pm
        self.assertEqual(list(pm.STAGES), ["1", "2", "3", "4", "5", "6"])

    def test_menu_matches_current_account_and_allocates_new_alias(self):
        import plan_a_menu as pm
        with tempfile.TemporaryDirectory() as tmp:
            report = Path(tmp)
            (report / "6.json").write_text(json.dumps({
                "account": "first@example.com", "last_stage": "add-ultra",
            }), encoding="utf-8")
            (report / "8.json").write_text(json.dumps({
                "account": "current@example.com", "last_stage": "initial",
            }), encoding="utf-8")
            records = pm.load_state_index(report)
            alias, matched, count = pm.resolve_alias(records, "CURRENT@example.com")
            self.assertEqual(alias, "8")
            self.assertEqual(matched["last_stage"], "initial")
            self.assertEqual(count, 1)
            alias, matched, count = pm.resolve_alias(records, "new@example.com")
            self.assertEqual((alias, matched, count), ("9", None, 0))

    def test_menu_does_not_ask_alias_when_account_is_detected(self):
        import plan_a_menu as pm
        records = [{
            "alias": "8", "account": "current@example.com",
            "last_stage": "initial", "mtime": 1,
        }]
        with patch.object(pm, "load_state_index", return_value=records), \
                patch.object(pm, "detect_current_account", return_value="current@example.com"), \
                patch("builtins.input", return_value="0") as prompt, \
                patch("sys.stdin.isatty", return_value=False):
            self.assertEqual(pm.main(), 0)
        prompt.assert_called_once_with("Vui lòng chọn [0-6]: ")

    def test_menu_stays_resident_and_reloads_between_operations(self):
        import plan_a_menu as pm
        records = [{
            "alias": "8", "account": "current@example.com",
            "last_stage": "initial", "mtime": 1,
        }]
        with patch.object(pm, "load_state_index", return_value=records) as states, \
                patch.object(pm, "detect_current_account", side_effect=[
                    "current@example.com", "current@example.com",
                    "current@example.com", "current@example.com", "next@example.com",
                ]) as detect, \
                patch("builtins.input", side_effect=["4", "1", "0"]), \
                patch("subprocess.call", return_value=0) as run:
            self.assertEqual(pm.main(), 0)
        self.assertEqual(run.call_count, 2)
        self.assertEqual(states.call_count, 5)
        self.assertEqual(detect.call_count, 5)

    def test_menu_rechecks_changed_account_before_running(self):
        import plan_a_menu as pm
        records = [
            {"alias": "8", "account": "old@example.com", "last_stage": "initial", "mtime": 1},
            {"alias": "9", "account": "new@example.com", "last_stage": "add-ultra", "mtime": 2},
        ]
        with patch.object(pm, "load_state_index", return_value=records), \
                patch.object(pm, "detect_current_account", side_effect=[
                    "old@example.com", "new@example.com",
                ]) as detect, \
                patch.object(pm, "watch_account_changes"), \
                patch("builtins.input", return_value="3"), \
                patch("subprocess.call", return_value=0) as run:
            self.assertIsNone(pm.menu_iteration(Path(".")))
        self.assertEqual(detect.call_count, 2)
        command = run.call_args.args[0]
        state_index = command.index("--state") + 1
        self.assertIn("9.json", command[state_index])
        self.assertNotIn("8.json", command[state_index])

    def test_account_watcher_reports_changed_account(self):
        import plan_a_menu as pm

        class StopEvent:
            def __init__(self):
                self.calls = 0

            def wait(self, _seconds):
                self.calls += 1
                return self.calls > 1

        records = [{
            "alias": "12", "account": "new@example.com",
            "last_stage": "initial", "mtime": 1,
        }]
        output = io.StringIO()
        with patch.object(pm, "detect_current_account", return_value="new@example.com"), \
                patch.object(pm, "load_state_index", return_value=records), \
                redirect_stdout(output):
            pm.watch_account_changes(Path("."), "old@example.com", StopEvent())
        self.assertIn("Phát hiện đổi tài khoản", output.getvalue())
        self.assertIn("new@example.com", output.getvalue())
        self.assertIn("bí danh 12", output.getvalue())

    def test_checkout_listener_recognizes_page_without_input_or_click(self):
        class Device:
            def __init__(self, text):
                self.text = text
                self.calls = 0

            def ui_text(self):
                self.calls += 1
                return self.text

        message = build_message(mu.STAGE_INITIAL, self.offers, mu.StateStore.empty())
        device = Device("30 GB + Gmail Professional Add On 开始日期：今天 US$2.89/month 订阅")
        with patch("builtins.input", side_effect=AssertionError("listener must not prompt")):
            self.assertTrue(mu.listen_checkout(message, device, timeout=1))
        self.assertEqual(device.calls, 1)

    def test_checkout_listener_accepts_completed_order_without_checkout(self):
        class Device:
            def ui_text(self):
                return "Google One 首页 当前方案 Lite (30 GB)"

        message = build_message(
            mu.STAGE_ADD_ULTRA, self.offers,
            state_for(mu.STAGE_INITIAL, [BASE, GMAIL], "p0"),
        )
        completed = purchase([BASE, ULTRA], "p1", 200)
        calls = []

        def order_completed():
            calls.append(True)
            return completed

        output = io.StringIO()
        with patch("builtins.input", side_effect=AssertionError("listener must not prompt")):
            with redirect_stdout(output):
                self.assertTrue(mu.listen_checkout(
                    message, Device(), order_completed, timeout=1,
                ))
        self.assertEqual(calls, [True])
        self.assertIn("không cần bấm lại", output.getvalue())

    def test_checkout_listener_times_out_instead_of_prompting(self):
        class Device:
            def ui_text(self):
                return "Google One 首页"

        message = build_message(mu.STAGE_INITIAL, self.offers, mu.StateStore.empty())
        with patch("builtins.input", side_effect=AssertionError("listener must not prompt")):
            with self.assertRaises(mu.StateError):
                mu.listen_checkout(message, Device(), timeout=0)

    def test_checkout_listener_stops_immediately_on_play_country_mismatch(self):
        class Device:
            def ui_text(self):
                return (
                    "Something went wrong Your purchase couldn't be completed. "
                    "Please update your Play account settings so that the selected "
                    "Play country matches your country of residence. Got it"
                )

        message = build_message(mu.STAGE_INITIAL, self.offers, mu.StateStore.empty())
        with self.assertRaises(mu.StateError) as ctx:
            mu.listen_checkout(message, Device(), timeout=10)
        self.assertIn("quốc gia", str(ctx.exception))

    def test_checkout_instructions_cover_all_plan_a_stages(self):
        expected = {
            mu.STAGE_INITIAL: ("thanh toán hôm nay", "tổng giá định kỳ"),
            mu.STAGE_ADD_ULTRA: ("giữ 30GB", "thay thế Gmail", "ngày hiệu lực", "tổng giá định kỳ"),
            mu.STAGE_STRIP_BASE: ("gỡ 30GB", "chỉ giữ Ultra"),
        }
        for stage, phrases in expected.items():
            with self.subTest(stage=stage):
                output = io.StringIO()
                with redirect_stdout(output):
                    mu.print_checkout_instructions({"stage": stage, "items": []})
                for phrase in phrases:
                    self.assertIn(phrase, output.getvalue())


if __name__ == "__main__":
    unittest.main()
