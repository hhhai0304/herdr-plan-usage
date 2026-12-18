"""Unit tests: parsers, config, cache scheduling, rendering, detection.

Run from the repo root:

    python -m unittest discover -s tests -t . -v

No test touches a credential or a network endpoint: every provider answer is a
literal, and every path is redirected into a temporary directory.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from planusage import cache, config, credentials, render, ui  # noqa: E402
from planusage.model import FetchError, headline, money, select, to_epoch, window, windows_now  # noqa: E402
from planusage.providers import (Provider, fetch_custom, opencode_forbidden,  # noqa: E402
                                 parse_antigravity_quota, parse_claude, parse_codex,
                                 commandcode_plan, parse_commandcode_credits,
                                 parse_deepseek, parse_opencode, parse_openrouter,
                                 parse_radius, registry, visible)


class TempEnv(unittest.TestCase):
    """Every path this plugin reads or writes points into a throwaway directory."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        self.addCleanup(self.tmp.cleanup)
        self.env = {
            "XDG_CONFIG_HOME": str(base / "config"),
            "XDG_CACHE_HOME": str(base / "cache"),
            "APPDATA": str(base / "appdata"),
            "PI_CODING_AGENT_DIR": str(base / "pi"),
            "HOME": str(base / "home"),
        }
        self.saved = {k: os.environ.get(k) for k in list(self.env) + [
            "CLAUDE_CONFIG_DIR", "CODEX_HOME", "OPENROUTER_API_KEY", "DEEPSEEK_API_KEY",
            "OPENCODE_API_KEY", "PLAN_USAGE_DEMO"]}
        os.environ.update(self.env)
        for name in ("CLAUDE_CONFIG_DIR", "CODEX_HOME", "OPENROUTER_API_KEY", "DEEPSEEK_API_KEY",
                     "OPENCODE_API_KEY", "PLAN_USAGE_DEMO"):
            os.environ.pop(name, None)
        (base / "home").mkdir(parents=True, exist_ok=True)

    def tearDown(self):
        for name, value in self.saved.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value

    def write_pi_auth(self, entries):
        path = Path(self.env["PI_CODING_AGENT_DIR"])
        path.mkdir(parents=True, exist_ok=True)
        (path / "auth.json").write_text(json.dumps(entries), encoding="utf-8")


class StandaloneConfigTest(TempEnv):
    def test_config_path_is_the_standalone_file(self):
        base = Path(self.env["APPDATA" if sys.platform == "win32" else "XDG_CONFIG_HOME"])
        self.assertEqual(config.config_path(), base / "plan-usage" / "config.toml")


# ── model ────────────────────────────────────────────────────────────

class ModelTest(unittest.TestCase):
    def test_to_epoch_accepts_seconds_millis_and_iso(self):
        self.assertEqual(to_epoch(1_700_000_000), 1_700_000_000)
        self.assertEqual(to_epoch(1_700_000_000_000), 1_700_000_000)
        self.assertEqual(to_epoch("2026-12-01T00:00:00Z"), 1796083200)
        self.assertIsNone(to_epoch("nope"))
        self.assertIsNone(to_epoch(0))
        self.assertIsNone(to_epoch(True))

    def test_to_epoch_survives_nanosecond_fractions(self):
        # agy writes 2026-11-24T16:13:35.753901215+07:00 — nine fractional digits
        self.assertIsNotNone(to_epoch("2026-11-24T16:13:35.753901215+07:00"))

    def test_money(self):
        self.assertEqual(money(6.43, "USD"), "$6.43")
        self.assertEqual(money("1", "CNY"), "\u00a51.00")
        self.assertEqual(money(3.5, "SEK"), "3.50 SEK")
        self.assertIsNone(money("n/a"))

    def test_window_reset_in_the_past_reads_zero(self):
        now = 1_000_000
        wins = windows_now({"windows": [
            window("session", used=80, resets_at=now - 10),
            window("weekly", used=40, resets_at=now + 10),
            window("balance", amount="$5.00"),
            {"kind": "bogus", "used": 1},
            {"kind": "weekly"},
        ]}, now)
        self.assertEqual(len(wins), 3)
        self.assertEqual(wins[0]["used"], 0)
        self.assertIsNone(wins[0]["resets_at"])
        self.assertEqual(wins[1]["used"], 40)
        self.assertEqual(wins[2]["amount"], "$5.00")

    def test_headline_picks_the_closest_limit(self):
        wins = [window("session", used=12), window("weekly", used=71)]
        self.assertEqual(headline(wins)["kind"], "weekly")
        self.assertEqual(headline([]), None)

    def test_select_filters_by_kind_label_and_model(self):
        wins = [window("session", used=1), window("weekly", used=2, model="Fable"),
                window("balance", amount="$1")]
        self.assertEqual(len(select(wins, [])), 3)
        self.assertEqual(select(wins, ["weekly"])[0]["model"], "Fable")
        self.assertEqual(select(wins, ["Balance"])[0]["kind"], "balance")
        # an unknown token keeps everything rather than blanking the row
        self.assertEqual(len(select(wins, ["nonsense"])), 3)


# ── parsers ──────────────────────────────────────────────────────────

class ParserTest(unittest.TestCase):
    def test_codex_windows_and_credits(self):
        wins = parse_codex({"rate_limit": {
            "primary_window": {"used_percent": 12, "limit_window_seconds": 18000, "reset_at": 1_700_000_000},
            "secondary_window": {"used_percent": 2, "limit_window_seconds": 604800,
                                 "reset_at": 1_700_500_000}},
            "credits": {"has_credits": False, "balance": "0"}})
        self.assertEqual([w["kind"] for w in wins], ["session", "weekly"])
        self.assertEqual(wins[0]["used"], 12)
        self.assertEqual(len(parse_codex({"rate_limit": {"primary_window": {"used_percent": 5},
                                                        "secondary_window": None}})), 1)

    def test_codex_balance_only_when_credits_exist(self):
        wins = parse_codex({"rate_limit": {}, "credits": {"has_credits": True, "balance": "3.5"}})
        self.assertEqual(wins[0]["kind"], "balance")
        self.assertEqual(wins[0]["amount"], "$3.50")

    def test_claude_five_hour_weekly_and_scoped_models(self):
        wins = parse_claude({
            "five_hour": {"utilization": 42, "resets_at": "2026-12-01T00:00:00Z"},
            "seven_day": {"utilization": 67, "resets_at": "2026-12-02T00:00:00Z"},
            "limits": [{"kind": "weekly_scoped", "percent": 83, "resets_at": None,
                        "scope": {"model": {"display_name": "Fable"}}}],
        })
        self.assertEqual([w["kind"] for w in wins], ["session", "weekly", "weekly"])
        self.assertEqual(wins[2]["model"], "Fable")
        self.assertEqual(wins[1]["used"], 67)

    def test_claude_credit_pool(self):
        wins = parse_claude({"spend": {"enabled": True, "percent": 42,
                                       "used": {"amount_minor": 4200, "currency": "USD", "exponent": 2},
                                       "limit": {"amount_minor": 10000, "currency": "USD", "exponent": 2}}})
        self.assertEqual(wins[0]["kind"], "credits")
        self.assertEqual(wins[0]["amount"], "$42.00 / $100.00")

    def test_claude_empty_document_is_a_format_error(self):
        self.assertEqual(parse_claude({}), [])

    def test_opencode_three_windows(self):
        wins = parse_opencode({"usage": {"rolling": {"percent": 0, "resetsAt": "2026-12-01T00:00:00Z"},
                                         "weekly": {"percent": 3}, "monthly": {"percent": 15}}})
        self.assertEqual([w["kind"] for w in wins], ["session", "weekly", "monthly"])
        self.assertEqual(wins[0]["resets_at"], 1796083200)

    def test_opencode_entitlement_body_becomes_a_readable_reason(self):
        body = json.dumps({"type": "error", "error": {"type": "EntitlementError",
                                                     "message": "OpenCode Go subscription required."}})
        self.assertIn("subscription", opencode_forbidden(body).lower())
        self.assertIsNone(opencode_forbidden('{"error":{"type":"authentication_error"}}'))
        self.assertIsNone(opencode_forbidden("not json"))

    def test_openrouter_budget(self):
        wins = parse_openrouter({"data": {
            "limit": 1, "limit_remaining": 0.75, "usage": 9.9,
            "effective_budget": {"spend_usd": 0.25, "resets_at": "2026-12-01T00:00:00Z"}}})
        self.assertEqual(wins[0]["kind"], "credits")
        self.assertEqual(wins[0]["used"], 25)
        self.assertEqual(wins[0]["amount"], "$0.25/$1.00")
        self.assertEqual(wins[0]["resets_at"], 1796083200)

    def test_openrouter_without_budget_reports_spend(self):
        wins = parse_openrouter({"data": {"limit": None, "usage_monthly": 12.5}})
        self.assertEqual(wins[0]["kind"], "spend")
        self.assertEqual(wins[0]["amount"], "$12.50")

    def test_deepseek_balance(self):
        wins = parse_deepseek({"balance_infos": [{"currency": "USD", "total_balance": "6.43"}]})
        self.assertEqual(wins[0]["amount"], "$6.43")
        self.assertIsNone(wins[0]["label"])
        self.assertEqual(parse_deepseek({"balance_infos": []}), [])

    def test_deepseek_keeps_every_currency_usd_first(self):
        # The API may list CNY first; the meter must not flip `$` and `\u00a5` on a reorder.
        wins = parse_deepseek({"balance_infos": [
            {"currency": "CNY", "total_balance": "7.59"},
            {"currency": "USD", "total_balance": "2.76"}]})
        self.assertEqual([w["amount"] for w in wins], ["$2.76", "\u00a57.59"])
        self.assertEqual([w["label"] for w in wins], ["Balance USD", "Balance CNY"])
        self.assertEqual(wins[0]["kind"], "balance")

    def test_deepseek_drops_a_currency_that_only_rounds_to_zero(self):
        # A real answer from the Pi's account: the drained CNY row came first and
        # won the old "take the first amount" rule while $2.40 sat in the next row.
        wins = parse_deepseek({"balance_infos": [
            {"currency": "CNY", "total_balance": "-0.00"},
            {"currency": "USD", "total_balance": "2.40"}]})
        self.assertEqual([w["amount"] for w in wins], ["$2.40"])
        self.assertIsNone(wins[0]["label"])

    def test_deepseek_zero_balances_still_read_zero(self):
        wins = parse_deepseek({"balance_infos": [{"currency": "USD", "total_balance": "0.00"}]})
        self.assertEqual(wins[0]["amount"], "$0.00")

    def test_radius_reads_the_available_balance(self):
        wins = parse_radius({"currency": "USD",
                             "balance": {"credit_balance": 10, "available": 10,
                                         "reserved": 0}})
        self.assertEqual([w["kind"] for w in wins], ["balance"])
        self.assertEqual(wins[0]["amount"], "$10.00")
        self.assertIsNone(wins[0]["used"])

    def test_radius_available_wins_over_credit_balance(self):
        wins = parse_radius({"currency": "USD",
                             "balance": {"credit_balance": 10, "available": 7.5}})
        self.assertEqual(wins[0]["amount"], "$7.50")

    def test_radius_without_a_balance_is_no_reading(self):
        self.assertEqual(parse_radius({"currency": "USD", "balance": {}}), [])
        self.assertEqual(parse_radius({}), [])

    def test_commandcode_windows_are_a_share_of_the_cap(self):
        wins = parse_commandcode_credits({"windowLimits": {
            "fiveHour": {"used": 1.4, "cap": 14, "resetAt": 1796117711489},
            "weekly": {"used": 7, "cap": 35, "resetAt": 1796704511489}},
            "credits": {"monthlyCredits": 69.5, "purchasedCredits": 0, "freeCredits": 0.5}})
        self.assertEqual([w["kind"] for w in wins], ["session", "weekly", "credits"])
        self.assertEqual([w["used"] for w in wins[:2]], [10.0, 20.0])
        self.assertEqual(wins[0]["amount"], "$1.40 / $14.00")
        self.assertEqual(wins[0]["resets_at"], 1796117711.489)
        self.assertEqual(wins[2]["amount"], "$70.00")
        self.assertIsNone(wins[2]["used"])

    def test_commandcode_without_a_cap_or_credits_keeps_what_it_has(self):
        self.assertEqual(parse_commandcode_credits({"windowLimits": {
            "fiveHour": {"used": 3, "cap": 0}, "weekly": {"cap": 35}}}), [])
        wins = parse_commandcode_credits({"windowLimits": {}, "credits": {"monthlyCredits": 0}})
        self.assertEqual(wins[0]["kind"], "credits")  # exhausted still shows, as $0.00
        self.assertEqual(wins[0]["amount"], "$0.00")

    def test_commandcode_plan_names(self):
        self.assertEqual(commandcode_plan({"data": {"planId": "individual-goat"}}), "GOAT")
        self.assertEqual(commandcode_plan({"data": {"planId": "individual-go"}}), "Go")
        self.assertEqual(commandcode_plan({"data": {"planId": "team-max"}}), "Max")
        self.assertEqual(commandcode_plan({"data": {"planId": "individual-go-annual"}}), "Go Annual")
        self.assertEqual(commandcode_plan({}), "")
        self.assertEqual(commandcode_plan({"data": None}), "")

    def test_antigravity_groups_become_weekly_windows(self):
        doc = {"groups": [{"displayName": "Claude and GPT models", "buckets": [
            {"bucketId": "3p-weekly", "displayName": "Weekly Limit Remaining",
             "window": "weekly", "resetTime": "2026-12-01T08:15:47Z", "remainingFraction": 0.75}]}]}
        wins = parse_antigravity_quota(doc)
        self.assertEqual(wins[0]["kind"], "weekly")
        self.assertEqual(wins[0]["used"], 25.0)
        self.assertEqual(wins[0]["model"], "Claude and GPT")
        self.assertEqual(wins[0]["resets_at"], 1796112947)

    def test_antigravity_unknown_window_keeps_its_name(self):
        doc = {"groups": [{"displayName": "Gemini", "buckets": [
            {"displayName": "Daily credits", "window": "per-day", "remainingFraction": 0.5}]}]}
        wins = parse_antigravity_quota(doc)
        self.assertEqual(wins[0]["kind"], "custom")
        self.assertEqual(wins[0]["label"], "Daily credits")
        self.assertEqual(wins[0]["used"], 50.0)

    def test_antigravity_keeps_one_row_per_group(self):
        # A work seat reports one group per model family; both must survive parsing.
        doc = {"groups": [
            {"displayName": "Gemini models", "buckets": [
                {"bucketId": "gemini-weekly", "displayName": "Weekly Limit Remaining",
                 "window": "weekly", "remainingFraction": 0.9, "resetTime": "2026-12-01T00:00:00Z"}]},
            {"displayName": "Claude models", "buckets": [
                {"bucketId": "3p-weekly", "displayName": "Weekly Limit Remaining",
                 "window": "weekly", "remainingFraction": 0.4, "resetTime": "2026-12-01T00:00:00Z"}]},
        ]}
        wins = parse_antigravity_quota(doc)
        self.assertEqual([w["model"] for w in wins], ["Gemini", "Claude"])
        self.assertEqual([round(w["used"]) for w in wins], [10, 60])
        self.assertEqual([w["kind"] for w in wins], ["weekly", "weekly"])

    def test_antigravity_several_buckets_in_one_group(self):
        doc = {"groups": [{"displayName": "Claude", "buckets": [
            {"bucketId": "3p-session", "window": "5h", "remainingFraction": 0.5},
            {"bucketId": "3p-weekly", "window": "weekly", "remainingFraction": 0.25}]}]}
        wins = parse_antigravity_quota(doc)
        self.assertEqual([w["kind"] for w in wins], ["session", "weekly"])
        self.assertEqual([round(w["used"]) for w in wins], [50, 75])

    def test_antigravity_group_name_fallbacks(self):
        # No displayName: modelFamily, then the bucket id, keep the group identifiable.
        wins = parse_antigravity_quota({"groups": [
            {"modelFamily": "MODEL_FAMILY_CLAUDE", "buckets": [
                {"bucketId": "3p-weekly", "window": "weekly", "remainingFraction": 0.5}]},
            {"buckets": [{"bucketId": "3p-weekly", "window": "weekly", "remainingFraction": 0.5}]},
        ]})
        self.assertEqual(wins[0]["model"], "Claude")
        self.assertEqual(wins[1]["model"], "Third-party")

    def test_antigravity_amount_only_bucket(self):
        wins = parse_antigravity_quota({"groups": [{"displayName": "Gemini", "buckets": [
            {"bucketId": "gemini-daily", "displayName": "Requests left", "window": "daily",
             "remainingAmount": "1200", "resetTime": "2026-12-01T00:00:00Z"}]}]})
        self.assertEqual(wins[0]["kind"], "custom")
        self.assertEqual(wins[0]["amount"], "1200")
        self.assertIsNone(wins[0]["used"])
        self.assertEqual(wins[0]["model"], "Gemini")

    def test_antigravity_bucket_without_a_reading_is_skipped(self):
        self.assertEqual(parse_antigravity_quota({"groups": [{"displayName": "X", "buckets": [
            {"bucketId": "x-weekly", "window": "weekly"}]}]}), [])


# ── config ───────────────────────────────────────────────────────────

class ConfigTest(TempEnv):
    def test_roundtrip_keeps_unknown_lines(self):
        path = config.config_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('# my settings\nlang = "en"\n\n[codex]\nlabel = "GPT"\nweird = inline\n',
                        encoding="utf-8")
        settings = config.load()
        self.assertEqual(settings.label("codex", "Codex"), "GPT")
        settings.set_provider("codex", label="CX")
        settings.save()
        text = path.read_text(encoding="utf-8")
        self.assertIn('label = "CX"', text)
        self.assertIn("# my settings", text)

    def test_accessors(self):
        settings = config.Settings({"values": {
            "stale_after": "60", "order": '["deepseek", "codex"]',
            "bar_errors": "true", "separator": " | ",
            "codex": {"enabled": "false", "bar": "false", "windows": '["session"]'}}})
        self.assertEqual(settings.stale_after, 60)
        self.assertEqual(settings.order, ["deepseek", "codex"])
        self.assertTrue(settings.bar_errors)
        self.assertEqual(settings.separator, " | ")
        self.assertIs(settings.enabled_setting("codex"), False)
        self.assertIsNone(settings.enabled_setting("deepseek"))  # auto
        self.assertFalse(settings.in_bar("codex"))
        self.assertEqual(settings.windows("codex"), ["session"])

    def test_bad_numbers_fall_back(self):
        settings = config.Settings({"values": {"stale_after": "soon", "order": "not json"}})
        self.assertEqual(settings.stale_after, 900)
        self.assertEqual(settings.order, [])

    def test_custom_providers_are_sections(self):
        settings = config.Settings({"values": {"custom.mine": {
            "name": "Mine", "command": "echo {}", "label": "MN"}}})
        found = settings.custom_providers()
        self.assertEqual(found[0]["id"], "mine")
        self.assertEqual(found[0]["name"], "Mine")

    def test_scalars_keep_their_types(self):
        parsed = config.parse('n = 900\nflag = false\nlist = ["a", "b"]\nname = "x"\n')
        values = parsed["values"]
        self.assertEqual(values["n"], 900)
        self.assertIs(values["flag"], False)
        self.assertEqual(values["list"], ["a", "b"])
        self.assertEqual(values["name"], "x")

    def test_save_writes_only_what_changed(self):
        settings = config.load()
        settings.set_provider("codex", label="GPT", bar=False)
        settings.save()
        text = config.config_path().read_text(encoding="utf-8")
        self.assertIn('label = "GPT"', text)
        self.assertIn("bar = false", text)
        self.assertNotIn("lang", text)          # untouched defaults are not written
        self.assertNotIn("stale_after", text)
        self.assertNotIn("_extra", text)
        reloaded = config.load()
        self.assertEqual(reloaded.label("codex", "x"), "GPT")
        self.assertFalse(reloaded.in_bar("codex"))


# ── cache ────────────────────────────────────────────────────────────

def fake_provider(pid="fake", fetch=None, presence=("login", "test")):
    return Provider(pid, "Fake", "FK", "custom", "?", fetch or (lambda: {"plan": "X", "windows": []}),
                    lambda: presence, "test")


class CacheTest(TempEnv):
    def settings(self):
        return config.load()

    def test_refresh_writes_and_records(self):
        provider = fake_provider(fetch=lambda: {"plan": "Pro", "windows": [window("weekly", used=5)]})
        data = cache.refresh([provider], 0, self.settings())
        self.assertEqual(data["fake"]["plan"], "Pro")
        self.assertIsNone(data["fake"]["error"])
        self.assertGreater(data["fake"]["fetched_at"], 0)
        # a second call inside the window does not fetch again
        calls = []
        provider.fetch = lambda: calls.append(1) or {"plan": "Pro", "windows": []}
        cache.refresh([provider], 300, self.settings())
        self.assertEqual(calls, [])

    def test_failure_keeps_the_last_good_reading(self):
        provider = fake_provider(fetch=lambda: {"plan": "Pro", "windows": [window("weekly", used=5)]})
        cache.refresh([provider], 0, self.settings())

        def boom():
            raise FetchError("expired", cli="fake")
        provider.fetch = boom
        data = cache.refresh([provider], 0, self.settings())
        self.assertEqual(data["fake"]["plan"], "Pro")
        self.assertEqual(data["fake"]["error"]["code"], "expired")
        self.assertEqual(data["fake"]["error"]["cli"], "fake")

    def test_retry_after_defers_the_next_attempt(self):
        provider = fake_provider(fetch=lambda: (_ for _ in ()).throw(FetchError("limited", 300)))
        cache.refresh([provider], 0, self.settings())
        calls = []
        provider.fetch = lambda: calls.append(1) or {"plan": "Pro", "windows": []}
        cache.refresh([provider], 0, self.settings())
        self.assertEqual(calls, [])

    def test_disabled_provider_is_not_fetched(self):
        settings = config.load()
        settings.set_provider("fake", enabled="false")
        calls = []
        provider = fake_provider(fetch=lambda: calls.append(1) or {"plan": "X", "windows": []})
        cache.refresh([provider], 0, settings)
        self.assertEqual(calls, [])

    def test_corrupt_cache_is_ignored(self):
        path = cache.cache_file()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{not json", encoding="utf-8")
        self.assertEqual(cache.load(), {})

    def test_demo_covers_every_provider(self):
        data = cache.demo([fake_provider("codex"), fake_provider("custom.mine")])
        self.assertIn("codex", data)
        self.assertIn("custom.mine", data)
        self.assertTrue(data["codex"]["windows"])


# ── rendering ────────────────────────────────────────────────────────

class RenderTest(TempEnv):
    def providers(self):
        return [Provider("codex", "Codex", "GPT", "codex", "?", lambda: {}, lambda: ("login", "x"), ""),
                Provider("deepseek", "DeepSeek", "DS", "deepseek", "?", lambda: {}, lambda: ("login", "x"), ""),
                Provider("opencode", "OpenCode", "OC", "opencode", "?", lambda: {}, lambda: ("login", "x"), "")]

    def states(self, now):
        return {
            "codex": {"plan": "Plus", "fetched_at": now, "error": None, "windows": [
                window("session", used=12, resets_at=now + 4 * 3600),
                window("weekly", used=2, resets_at=now + 6 * 86400)]},
            "deepseek": {"plan": "", "fetched_at": now, "error": None,
                         "windows": [window("balance", amount="$6.43")]},
            "opencode": {"fetched_at": now, "error": {"code": "unentitled", "detail": "No active subscription"},
                         "windows": []},
        }

    def test_bar_shows_percent_for_quotas_and_money_for_balances(self):
        now = 1_000_000
        text = render.bar_text(self.providers(), self.states(now), now, config.load())
        self.assertIn("GPT 12/02", text)
        self.assertIn("DS $6.43", text)
        self.assertNotIn("OC", text)  # no reading, and bar_errors is off

    def test_bar_shows_one_balance_per_currency_pair(self):
        # DeepSeek keeps a USD and a CNY balance; the bar leads with one, not both.
        now = 1_000_000
        states = self.states(now)
        states["deepseek"]["windows"] = [
            window("balance", amount="$2.76", label="Balance USD"),
            window("balance", amount="\u00a57.59", label="Balance CNY")]
        text = render.bar_text(self.providers(), states, now, config.load())
        self.assertIn("DS $2.76", text)
        self.assertNotIn("\u00a5", text)

    def test_bar_marks_a_stale_reading(self):
        now = 1_000_000
        states = self.states(now)
        states["codex"]["fetched_at"] = now - 1000
        settings = config.Settings({"values": {"stale_after": "900"}})
        self.assertIn("GPT ~12/02", render.bar_text(self.providers(), states, now, settings))

    def test_bar_respects_bar_false_and_error_flag(self):
        now = 1_000_000
        settings = config.Settings({"values": {"bar_errors": "true",
                                               "codex": {"bar": "false"}}})
        text = render.bar_text(self.providers(), self.states(now), now, settings)
        self.assertNotIn("GPT", text)
        self.assertIn("OC \u26a0", text)

    def test_bar_window_filter(self):
        now = 1_000_000
        settings = config.Settings({"values": {"codex": {"windows": '["weekly"]'}}})
        text = render.bar_text(self.providers(), self.states(now), now, settings)
        self.assertIn("GPT 02%", text)

    def test_panel_renders_every_width_without_error(self):
        now = 1_000_000
        for width in (60, 76, 120):
            lines = render.panel_lines(self.providers(), self.states(now), now, False,
                                       width, config.load())
            plain = [render.ANSI.sub("", line) for line in lines]
            self.assertTrue(any("Codex" in line for line in plain))
            self.assertTrue(any("No active subscription" in line for line in plain))
            self.assertLessEqual(max(len(line) for line in plain), width + 2)

    def test_panel_truncates_a_long_group_name(self):
        provider = Provider("antigravity", "Antigravity", "AGY", "antigravity", "?",
                            lambda: {}, lambda: ("login", "x"), "")
        now = 1_000_000
        data = {"antigravity": {"plan": "Free", "fetched_at": now, "error": None, "windows": [
            window("weekly", used=40, resets_at=now + 3600,
                   model="Claude Sonnet, Opus, GPT-OSS and a very long family name")]}}
        lines = render.panel_lines([provider], data, now, False, 76, config.load())
        widest = max(render.width(line) for line in lines)
        self.assertLessEqual(widest, 78)
        self.assertTrue(any("\u2026" in render.ANSI.sub("", line) for line in lines))

    def test_panel_always_shows_every_window(self):
        now = 1_000_000
        lines = render.panel_lines(self.providers(), self.states(now), now, False, 76, config.load())
        plain = [render.ANSI.sub("", line) for line in lines]
        self.assertTrue(any("5h" in line for line in plain))
        self.assertTrue(any("Weekly" in line for line in plain))
        self.assertFalse(any("Compact" in line for line in plain))

    def test_web_payload_carries_every_meter_the_panel_shows(self):
        now = 1_000_000
        payload = render.web_payload(self.providers(), self.states(now), now, config.load())
        by_id = {p["id"]: p for p in payload["providers"]}
        self.assertEqual(sorted(by_id), ["codex", "deepseek", "opencode"])
        codex = by_id["codex"]
        self.assertEqual(codex["plan"], "Plus")
        self.assertEqual([m["used"] for m in codex["meters"]], [12, 2])
        self.assertEqual([m["label"] for m in codex["meters"]], ["5h", "Weekly"])
        self.assertEqual(codex["meters"][0]["severity"], "green")
        self.assertEqual(codex["meters"][0]["reset_left"], "4h0m")
        self.assertTrue(codex["colour"].startswith("rgb("))
        self.assertEqual(by_id["deepseek"]["meters"][0]["amount"], "$6.43")
        self.assertIsNone(by_id["deepseek"]["meters"][0]["used"])
        self.assertIn("No active subscription", by_id["opencode"]["error"])
        self.assertIn("GPT 12/02", payload["bar"])

    def test_web_payload_flags_a_stale_reading(self):
        now = 1_000_000
        states = self.states(now)
        states["codex"]["fetched_at"] = now - 1000
        settings = config.Settings({"values": {"stale_after": "900"}})
        payload = render.web_payload(self.providers(), states, now, settings)
        codex = next(p for p in payload["providers"] if p["id"] == "codex")
        self.assertTrue(codex["stale"])
        self.assertEqual(codex["age"], "16m ago")

    def test_hidden_absent_provider_is_not_rendered(self):
        provider = Provider("claude", "Claude Code", "Claude", "claude", "?",
                            lambda: {}, lambda: ("absent", "not installed"), "")
        data = {"claude": {"error": {"code": "nologin"}}}
        lines = render.panel_lines([provider], data, time.time(), False, 76, config.load())
        self.assertFalse(any("Claude" in render.ANSI.sub("", line) for line in lines))

    def test_setup_rows_report_detection_and_state(self):
        now = time.time()
        settings = config.load()
        rows = ui.rows_of(self.providers(), settings, self.states(now))
        by_id = {row["id"]: row for row in rows}
        self.assertEqual(by_id["codex"]["state"], "ready")
        self.assertEqual(by_id["opencode"]["state"], "unentitled")
        self.assertIn("subscription", by_id["opencode"]["problem"])
        self.assertTrue(by_id["codex"]["enabled"])

    def test_setup_lines_fit_the_width(self):
        rows = ui.rows_of(self.providers(), config.load(), self.states(time.time()))
        for width in (60, 92):
            lines = render.setup_lines(rows, 0, "", width)
            plain = [render.ANSI.sub("", line) for line in lines]
            self.assertLessEqual(max(len(line) for line in plain), width + 1)

    def test_setup_marks_a_ready_but_switched_off_agent(self):
        settings = config.load()
        settings.set_provider("codex", enabled=False)
        rows = ui.rows_of(self.providers(), settings, self.states(time.time()))
        lines = [render.ANSI.sub("", line) for line in render.setup_lines(rows, 0, "", 92)]
        codex = next(line for line in lines if "Codex" in line)
        self.assertIn("[ ]", codex)
        self.assertIn("hidden", codex)
        self.assertNotIn("bar on", codex)
        deep = next(line for line in lines if "DeepSeek" in line)
        self.assertIn("label \"DS\"", deep)

    def test_detail_json_is_data_not_a_screen(self):
        # What the Herdr app's mod draws: numbers stay numbers, texts arrive formatted.
        now = 1_000_000
        doc = render.detail_json(self.providers(), self.states(now), now, config.load())
        by_id = {a["id"]: a for a in doc["accounts"]}
        self.assertEqual(by_id["codex"]["plan"], "Plus")
        self.assertEqual(by_id["codex"]["windows"][0]["used"], 12)
        self.assertEqual(by_id["codex"]["windows"][0]["label"], "5h")
        self.assertIn("\u00b7", by_id["codex"]["windows"][0]["reset"])
        self.assertNotIn("\x1b", json.dumps(doc))  # no colour escapes in data
        balance = by_id["deepseek"]["windows"][0]
        self.assertIsNone(balance["used"])
        self.assertEqual(balance["amount"], "$6.43")
        self.assertEqual(balance["reset"], "")  # a balance has no reset time
        self.assertEqual(by_id["opencode"]["error"], "No active subscription")
        self.assertIn("updated", doc)

    def test_detail_json_severity_follows_the_percentage(self):
        provider = Provider("codex", "Codex", "GPT", "codex", "?",
                            lambda: {}, lambda: ("login", "x"), "")
        now = 1_000_000
        for used, expected in ((10, "green"), (55, "yellow"), (80, "red")):
            data = {"codex": {"fetched_at": now, "error": None,
                               "windows": [window("session", used=used, resets_at=now + 600)]}}
            got = render.detail_json([provider], data, now, config.load())["accounts"][0]
            self.assertEqual(got["windows"][0]["severity"], expected)

    def test_detail_json_zeroes_a_window_whose_reset_passed(self):
        provider = Provider("codex", "Codex", "GPT", "codex", "?",
                            lambda: {}, lambda: ("login", "x"), "")
        now = 1_000_000
        data = {"codex": {"fetched_at": now, "error": None,
                           "windows": [window("session", used=97, resets_at=now - 60)]}}
        got = render.detail_json([provider], data, now, config.load())["accounts"][0]
        self.assertEqual(got["windows"][0]["used"], 0)
        self.assertEqual(got["windows"][0]["reset"], "")


# ── registry + credentials ───────────────────────────────────────────

class RegistryTest(TempEnv):
    def test_all_agents_are_registered(self):
        ids = [p.id for p in registry(config.load())]
        for pid in ("claude", "codex", "opencode", "openrouter", "deepseek", "antigravity",
                    "commandcode", "radius"):
            self.assertIn(pid, ids)

    def test_order_override(self):
        settings = config.Settings({"values": {"order": '["deepseek", "codex"]'}})
        ids = [p.id for p in registry(settings)]
        self.assertEqual(ids[:2], ["deepseek", "codex"])

    def test_custom_provider_from_config(self):
        settings = config.Settings({"values": {"custom.mine": {
            "name": "Mine", "command": "true", "label": "MN"}}})
        providers = registry(settings)
        self.assertEqual(providers[-1].id, "custom.mine")
        self.assertEqual(providers[-1].short, "MN")

    def test_claude_second_account_gets_its_own_row(self):
        settings = config.Settings({"values": {"claude": {
            "dirs": json.dumps(["~/.claude", "~/.claude-acc2"])}}})
        ids = [p.id for p in registry(settings) if p.id.startswith("claude")]
        self.assertEqual(ids, ["claude", "claude2"])

    def test_codex_reads_pi_login(self):
        self.write_pi_auth({"openai-codex": {"type": "oauth", "access": "tok",
                                             "accountId": "acc-1", "expires": 4_000_000_000_000}})
        cred = credentials.codex_cred()
        self.assertEqual(cred["source"], "pi:openai-codex")
        self.assertEqual(cred["account"], "acc-1")
        codex = next(p for p in registry(config.load()) if p.id == "codex")
        self.assertEqual(codex.detect()["state"], "ready")

    def test_pi_gateway_key_is_used_for_opencode(self):
        self.write_pi_auth({"opencode-go": {"type": "api_key", "key": "oc_sk_x"}})
        self.assertEqual(credentials.opencode_cred()["token"], "oc_sk_x")

    def test_radius_reads_the_pi_login(self):
        self.write_pi_auth({"radius": {"type": "oauth", "access": "tok", "expires": 4_000_000_000_000}})
        cred = credentials.radius_cred()
        self.assertEqual(cred["token"], "tok")
        self.assertEqual(cred["source"], "pi:radius")
        provider = next(p for p in registry(config.load()) if p.id == "radius")
        self.assertEqual(provider.detect()["state"], "ready")

    def test_commandcode_reads_the_pi_login(self):
        self.write_pi_auth({"command-code": {"type": "api_key", "key": "cmd_sk_x"}})
        cred = credentials.commandcode_cred()
        self.assertEqual(cred["token"], "cmd_sk_x")
        self.assertEqual(cred["source"], "pi:command-code")
        provider = next(p for p in registry(config.load()) if p.id == "commandcode")
        self.assertEqual(provider.detect()["state"], "ready")

    def test_expired_oauth_is_reported_not_refreshed(self):
        self.write_pi_auth({"openai-codex": {"type": "oauth", "access": "tok", "expires": 1_000}})
        cred = credentials.codex_cred()
        with self.assertRaises(FetchError) as caught:
            credentials.check_expiry(cred)
        self.assertEqual(caught.exception.code, "expired")

    def test_absent_agent_is_hidden_by_default_and_can_be_forced(self):
        provider = Provider("x", "X", "X", "custom", "?", lambda: {}, lambda: ("absent", "nope"), "")
        self.assertFalse(visible(provider, config.load()))
        forced = config.Settings({"values": {"x": {"enabled": "true"}}})
        self.assertTrue(visible(provider, forced))

    def test_custom_command_is_parsed(self):
        code = ("import json;print(json.dumps({'plan':'P','windows':"
                "[{'kind':'weekly','used':40,'resets_at':'2026-12-01T00:00:00Z'}]}))")
        result = fetch_custom(f'"{sys.executable}" -c "{code}"')
        self.assertEqual(result["plan"], "P")
        self.assertEqual(result["windows"][0]["used"], 40)
        with self.assertRaises(FetchError):
            fetch_custom(f'"{sys.executable}" -c "print(1)"')


# ── CLI ─────────────────────────────────────────────────────────────

class CliTest(TempEnv):
    def run_cli(self, *args):
        return subprocess.run([sys.executable, str(ROOT / "plan_usage.py"), *args],
                              capture_output=True, text=True, timeout=60)

    def test_bar_demo_prints_one_line(self):
        result = self.run_cli("bar", "--demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(result.stdout.strip().splitlines()), 1)
        for label in ("GPT", "DS", "AGY", "CC"):
            self.assertIn(label, result.stdout)

    def test_detect_json_lists_every_provider(self):
        result = self.run_cli("detect", "--json")
        self.assertEqual(result.returncode, 0, result.stderr)
        rows = json.loads(result.stdout)
        ids = {row["id"] for row in rows}
        self.assertIn("codex", ids)
        self.assertIn("antigravity", ids)

    def test_unknown_command_exits_with_usage(self):
        result = self.run_cli("nonsense")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("plan_usage.py bar", result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()
