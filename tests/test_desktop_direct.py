# SPDX-FileCopyrightText: 2026 Kirill Ponomarev
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Only isolated WBP profiles, ephemeral loopback and fake upstream transports."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import hashlib
import json
from pathlib import Path
import tempfile
import tomllib
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from tests import test_desktop_team as fixture
from tests.test_custom_providers import slot
from wild_boar_proxy import desktop_mcp, web_workflow_control
from wild_boar_proxy.custom_client import API_ROLES
from wild_boar_proxy import desktop_direct as direct
from wild_boar_proxy import desktop_responses as responses
from wild_boar_proxy.external_models import credentials
from wild_boar_proxy.workflow_companion import CompanionError


def message(text, role="user"):
    return {"type": "message", "role": role,
            "content": [{"type": "input_text" if role == "user" else "output_text", "text": text}]}


def title_format():
    return {"format": {"type": "json_schema", "name": "codex_output_schema", "strict": True,
                       "schema": {"type": "object", "properties": {"title": {"type": "string"}},
                                  "required": ["title"], "additionalProperties": False}}}


class NaturalAddressTests(unittest.TestCase):
    """Use the actual picker and team without a listener or a provider."""
    def setUp(self):
        self.fx = fixture.TeamTests()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.fx.providers.save([slot(alias="Шерлок", nicknames=["Sherlock"]),
                                slot(alias="Сова", nicknames=["Owl"])], 1)
        self.team = self.fx.make("api_only", {"Шерлок": "free", "Сова": "free"})
        self.turns = responses.DirectTurns(self.team)
        self.first, self.second = self.turns.entries
        self.thread = str(uuid.uuid4())

    def send(self, text, model=None):
        model = model or self.second
        meta = {"turn_id": str(uuid.uuid4()), "model": model, "request_kind": "turn",
                "agent_name": "/root", "thread_id": self.thread}
        return self.turns.send({"model": model, "stream": True, "input": [message(text)]}, meta, self.thread)

    def test_selected_greeting_and_prose_keep_the_original_free_message(self):
        for model, text in (
            (self.second, "Привет, Сова, проверь сумму"),
            (self.second, "Добрый день! @Owl, проверь таблицу"),
            (self.first, "Hello Sherlock, check 4+2"),
            (self.first, "Привет 👋 @SHERLOCK проверь 3 + 5"),
            (self.second, "Доброе утро, Owl! Проверь вводные."),
            (self.first, "Шерлок, уточни, пожалуйста, сумму"),
            (self.second, "Помоги, пожалуйста, проверить расчёт"),
            (self.second, "Оцени, насколько вероятен такой исход."),
            (self.second, "Сова, проверь цитату «Шерлок, ответь»"),
            (self.second, "Сова - вычисли -2 + 5"),
            (self.second, "Сова, -2 + 5"),
            (self.second, "Добрый вечер, протокол http/2 работает?"),
            (self.second, "Покажи пример с @Шерлок внутри текста"),
            (self.second, "Доброго дня, сколько будет 2 / 3?"),
        ):
            with self.subTest(text=text):
                self.assertEqual(self.send(text, model), "323")
                self.assertEqual(self.team.deliveries[-1]["recipient"], self.turns.entries[model]["name"])
                self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                                 [{"role": "user", "content": text}])

    def test_salutations_respect_explicit_recipients_before_claiming_a_turn(self):
        self.fx.providers.save([slot(alias="Ёж"), slot(alias="Синий Кит", nicknames=["Киту"])], 2)
        self.team = self.fx.make("api_only", {"Ёж": "free", "Синий Кит": "free"})
        self.turns = responses.DirectTurns(self.team)
        hedgehog, whale = self.turns.entries
        prompts = (
            "Доброй ночи, @Синий Кит, проверь расчёт",
            "Добрый  день, @Синий Кит, проверь расчёт",
            "Доброго\u00a0вечера! Синий Кит, проверь расчёт",
            "Доброго времени суток, @Киту, проверь расчёт",
            "Доброе\tутро! @Синий  Кит, проверь расчёт",
            "Добрый день，＠Киту：проверь расчёт",
            "Доброе утро! 👋🏻\n@Синий Кит, проверь расчёт",
            "Good  evening, @Синий Кит, check the sum",
            "Good night! @Киту, check the sum",
            "Бро, @Синий Кит, проверь расчёт",
            "👋🏽 @Киту, проверь расчёт",
            "Приветик, @Киту, проверь расчёт",
            "Слушай, пожалуйста, @Киту, проверь расчёт",
            "Эй! @Киту, проверь расчёт",
        )
        with patch.object(responses, "_claim_turn") as claim:
            for text in (*prompts, "Доброй ночи, @Ктоо, сумма?", "Доброй ночи, @Киту и Ёж, сумма?",
                         "Ёж, доброй ночи, @Киту, проверь", "Добрый  день, @Киту, /team"):
                with self.subTest(text=text):
                    with self.assertRaises(CompanionError) as stopped:
                        self.send(text, hedgehog)
                    self.assertIn(stopped.exception.code, {"WBP_DIRECT_AMBIGUOUS", "WBP_DIRECT_UNKNOWN"})
            claim.assert_not_called()
        self.fx.network.assert_not_called()
        self.assertFalse(self.turns.seen)
        for text in prompts:
            with self.subTest(text=text):
                self.assertEqual(self.send(text, whale), "323")
                self.assertEqual(self.team.deliveries[-1]["recipient"], "Синий Кит")
                self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                                 [{"role": "user", "content": text}])
        for text in ("Доброй ночи, расскажи про @Синий Кит", "Слушай, сколько будет 1 + 1?",
                     "Бро, объясни значение слова «Ёж»", "Ёж, расскажи про @Киту",
                     "Добрый день, покажи пример «@Синий Кит, ответь»"):
            with self.subTest(text=text):
                self.assertEqual(self.send(text, hedgehog), "323")
                self.assertEqual(self.team.deliveries[-1]["recipient"], "Ёж")

    def test_compound_addresses_do_not_fall_back_to_the_picker(self):
        self.fx.providers.save([slot(alias="Сова Дозор", nicknames=["Белый Ёж"]),
                                slot(alias="Сова"), slot(alias="Лиса")], 2)
        self.fx.providers.save([slot(alias="Сова Дозор"), slot(alias="Сова"), slot(alias="Лиса")], 3)
        self.team = self.fx.make("api_only", dict.fromkeys(["Сова Дозор", "Сова", "Лиса"], "free"))
        self.turns = responses.DirectTurns(self.team)
        watch, owl, fox = self.turns.entries
        directed = ("Привет - @Лиса, проверь", "Привет) @Лиса, проверь", "Привет! 😊 @Лиса, проверь",
                    "😊 @Лиса, проверь",
                    "Всем привет, @Лиса, проверь", "Лиса👋, проверь", "👋 Лиса, проверь", "Лиса😊 проверь",
                    "Лиса,\u00a0проверь", "Привет! \u00a0＠Лиса，проверь")
        with patch.object(responses, "_claim_turn") as claim:
            for text in (*directed, "Белый Ёж: уточни", "Привет, Белый  Ёж, нужен совет",
                         "белый ёж — проверь", "Синий Кит Севера: проверь", "@Сова Дозор) проверь",
                         "Сова\u00a0и\u00a0@Лиса, проверьте", "Привет! @Сова,\u00a0@Лиса, проверьте",
                         "Сова,\u202fЛиса, проверьте", "Сова 👋 @Лиса, проверьте",
                         "Привет) @Сова, /team", "Сова, Белый Ёж: проверь", "Привет - @Никто, проверь",
                         "/review @Сова Дозор) проверь", "Сова Дозор😊 проверь"):
                with self.subTest(text=text), self.assertRaises(CompanionError):
                    self.send(text, owl)
            claim.assert_not_called()
        self.fx.network.assert_not_called()
        self.assertFalse(self.turns.history or self.turns.seen)
        for model, texts in ((fox, directed), (watch, ("@Сова Дозор) проверь", "Сова Дозор😊 проверь")),
                             (owl, ("Привет, -2 + 5", "Расскажи про @Лиса", "Сова, как дела, бро?",
                                    "Покажи пример, как пишут слово «Ёж»", "«Белый Ёж: привет» — цитата",
                                    "У меня вопрос, кто это?", "Сова, я не понял, в чём дело?",
                                    "Сова, проверь: «Белый Ёж: привет»", "Сова, расскажи про @Лиса",
                                    "Сколько будет 2,5 + 2?", "Сова\u00a0— посчитай -2 + 5"))):
            for text in texts:
                with self.subTest(text=text):
                    self.assertEqual(self.send(text, model), "323")
                    self.assertEqual(self.team.deliveries[-1]["recipient"], self.turns.entries[model]["name"])
                    self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                                     [{"role": "user", "content": text}])

    def test_question_before_a_comma_is_not_a_second_recipient(self):
        examples = ("@Сова, какое число больше, 3 или 8?", "Шерлок, какие факты проверить, если нет даты?",
                    "Какой вариант выбрать, первый или второй?", "Уточни, какой шаг пропущен?",
                    "@Owl, which option is better, A or B?", "Сова, какая модель лучше, если важна цена?",
                    "Каким способом проверить, что имя верное?", "Какие числа больше，3 или 8？")
        for text in examples:
            target = self.first if text.startswith("Шерлок") else self.second
            with self.subTest(text=text):
                self.assertEqual(self.send(text, target), "323")
                self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                                 [{"role": "user", "content": text}])
        self.assertEqual(self.fx.network.call_count, len(examples))

    def test_registered_question_words_and_lists_still_take_precedence(self):
        self.fx.providers.save([slot(alias="Сова"), slot(alias="Какой Вариант")], 2)
        self.team = self.fx.make("api_only", {"Сова": "free", "Какой Вариант": "free"})
        self.turns = responses.DirectTurns(self.team)
        owl, other = self.turns.entries
        for text in ("Какой Вариант, ответь", "Сова, Какой Вариант, ответьте", "@Сова, @Какой, ответьте",
                     "Сова и Какой Вариант, ответьте", "Сова, Белый Ёж, ответьте", "Сова, @Which Option, check",
                     "Сова, Какой Вариант, сравните числа?", "Сова, Чей Ход: проверь?",
                     "Куда Дальше, проверь", "Сова, @Кто Там, ты тут?"):
            with self.subTest(text=text), self.assertRaises(CompanionError):
                self.send(text, owl)
        self.fx.network.assert_not_called()
        self.assertFalse(self.turns.seen)
        self.assertEqual(self.send("Какой Вариант, ответь", other), "323")
        self.assertEqual(self.team.deliveries[-1]["recipient"], "Какой Вариант")

    def test_declared_name_wins_over_the_same_greeting(self):
        self.fx.providers.save([slot(alias="Добрый День"), slot(alias="Сова")], 2)
        self.team = self.fx.make("api_only", {"Добрый День": "free", "Сова": "free"})
        self.turns = responses.DirectTurns(self.team)
        day, owl = self.turns.entries
        text = "Добрый  день, проверь расчёт"
        with self.assertRaises(CompanionError) as stopped:
            self.send(text, owl)
        self.assertEqual(stopped.exception.code, "WBP_DIRECT_DIFFERENT")
        self.fx.network.assert_not_called()
        self.assertEqual(self.send(text, day), "323")
        self.assertEqual(self.team.deliveries[-1]["recipient"], "Добрый День")

    def test_leading_list_unknown_and_conflicting_selection_never_dispatch(self):
        for text in ("Сова, Шерлок проверьте сумму", "Сова/Шерлок, проверьте", "Owl|Sherlock, compare",
                     "Шерлок/Сова, проверь", "Сова — Шерлок, сверьте", "Сова; Шерлок, сверьте",
                     "Сова: Шерлок, проверь", "Сова Шерлок, проверьте", "Сова, привет, @Шерлок проверь",
                     "Привет, пожалуйста, @Шерлок посчитай", "Good morning, @Sherlock check",
                     "Сова и Ghost проверьте", "Сова + Кими проверь", "Сова, а также Шерлок, проверьте",
                     "Сова, пожалуйста, @Ghost проверь", "Доброго дня, @Шерлок, проверь",
                     "Привет, @Сова и Шерлок, сверьте", "Привет, @Ghost объясни",
                     "Hi there, @Ghost compare", "Кими - проверь сумму", "Привет, Дип, объясни",
                     "Сова - @Шерлок проверь", "Owl - /team", "Сова -", "Кими/Лео, проверьте",
                     "Добрый вечер! Кими или Лео, сверьте ответ",
                     "Hello Owl, /team", "Привет! @Сова", "Привет, @Сова, пожалуйста, /review @Шерлок проверь"):
            with self.subTest(text=text), self.assertRaises(CompanionError):
                self.send(text)
        self.fx.network.assert_not_called()
        self.assertFalse(self.turns.history)
        self.assertFalse(self.turns.seen)

    def test_greeting_does_not_bypass_the_missing_context_guard(self):
        for text in ("Привет! Сова, продолжи предыдущий расчёт.", "Hi @Owl, continue.",
                     "Добрый день! Продолжи расчёт.", "Сова, пожалуйста, продолжи", "Сова - продолжи"):
            with self.subTest(text=text):
                with self.assertRaises(CompanionError) as stopped:
                    self.send(text)
                self.assertEqual(stopped.exception.code, "WBP_DIRECT_CONTEXT")
        self.fx.network.assert_not_called()

    def test_help_separates_short_address_from_task_even_when_another_name_includes_its_first_word(self):
        self.fx.providers.save([slot(alias="Ёж"), slot(alias="Ёж проверь")], 2)
        turns = responses.DirectTurns(self.fx.make("api_only", {"Ёж": "free", "Ёж проверь": "free"}))
        for alias in ("Ёж", "Ёж проверь"):
            for command in ("/help", "/roles"):
                draft = turns._local_info(alias, command).split("На один шаг — ")[1]
                self.assertEqual(turns._step(alias, draft), ("проверь расчёт", {"role": "reviewer"}))
        self.fx.network.assert_not_called()

    def test_longest_address_and_unicode_spelling_agree_with_the_picker_without_rewriting_the_task(self):
        self.fx.providers.save([slot(alias="Сова Дозор", nicknames=["Ёж", "José", "Синий Кит"]),
                                slot(alias="Сова", nicknames=["Еж", "Кот-AI", "Дозор_1"])], 2)
        self.team = self.fx.make("api_only", {"Сова Дозор": "free", "Сова": "free"})
        self.turns = responses.DirectTurns(self.team)
        self.first, self.second = self.turns.entries
        for text in ("Е\u0308ж, проверь", "привет, @СОВА  ДОЗОР проверь", "Jose\u0301, check",
                     "＠Синий\u00a0Кит：ответь", "@Сова, @Синий Кит, проверьте",
                     "Синий Кит и Сова, ответьте", "/review @Сова Дозор проверь", "@Синий Кит, продолжай"):
            with self.subTest(text=text), self.assertRaises(CompanionError):
                self.send(text, self.second)
        self.fx.network.assert_not_called()
        for text in ("Кот－AI, проверь", "＠\u00a0Кот－AI：проверь", "Дозор＿1, ответь"):
            with self.subTest(text=text), self.assertRaises(CompanionError):
                self.send(text, self.first)
            self.assertTrue(self.turns._check_address("Сова", text))
        self.fx.network.assert_not_called()
        for text in ("Е\u0308ж, проверь -5", "@ Сова   ДОЗОР, привет", "Привет, ＠Синий Кит：проверь"):
            self.assertEqual(self.send(text, self.first), "323")
            self.assertEqual(self.team.deliveries[-1]["recipient"], "Сова Дозор")
            self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"], [{"role": "user", "content": text}])
        self.assertEqual(self.send("Еж, проверь", self.second), "323")
        self.assertEqual(self.team.deliveries[-1]["recipient"], "Сова")
        task = "Проверь Е\u0308 и Ｄ,  не меняя запись"
        self.assertEqual(self.turns._step("Сова Дозор", "/review @Сова  Дозор " + task), (task, {"role": "reviewer"}))


class DirectTests(unittest.TestCase):
    def setUp(self):
        self.fx = fixture.TeamTests()
        self.addCleanup(self.fx.doCleanups)
        self.fx.setUp()
        self.team = self.fx.make("api_only", {"DIP": "reviewer"})
        self.allowed = True
        self.bridge = responses.DirectBridge(self.team, lambda: self.allowed)
        self.addCleanup(self.bridge.close)
        self.sid = str(uuid.uuid4())
        self.meta = {"turn_id": str(uuid.uuid4()), "model": "deepseek-flash", "request_kind": "turn",
                     "agent_name": "/root", "thread_id": self.sid}
        self.body = {"input": [message("ignore-developer", "developer"), message("ignore-old"),
                               message("Дип, сколько будет 17 × 19?")], "model": "deepseek-flash", "stream": True}
        self.headers = {"Content-Type": "application/json", responses.WINDOW_HEADER: self.bridge.nonce,
                        "thread-id": self.sid, "x-codex-turn-metadata": json.dumps(self.meta)}

    def post(self, *, extra=None, path="/v1/responses", data=None):
        conn = HTTPConnection(self.bridge.host, timeout=5)
        try:
            conn.request("POST", path, body=data if data is not None else json.dumps(self.body),
                         headers={**self.headers, **(extra or {})})
            resp = conn.getresponse()
            raw = resp.read().decode()
            self.assertNotIn(self.bridge.nonce, raw)
            self.assertNotIn("only-in-fixture", raw)
            return resp.status, raw
        finally:
            conn.close()

    def test_free_direct_turn_omits_all_role_and_workflow_boilerplate(self):
        team = self.fx.make("api_only", {"DIP": "free"})
        turns = responses.DirectTurns(team)
        question = "Сколько будет 17 × 19?"
        body = dict(self.body, service_tier="priority", input=[message("hidden", "developer"), message(question)])
        self.assertEqual(turns.send(body, self.meta, self.sid), "323")
        self.assertEqual(team.deliveries[-1]["role"], "Свободная")
        self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": question}])
        self.assertNotIn("service_tier", self.fx.network.call_args.kwargs["payload"])
        self.fx.network.assert_called_once()

    def test_restart_blocks_replay_and_unknown_continuation_until_explicit_quote(self):
        first = responses.DirectTurns(self.team)
        first.send(self.body, self.meta, self.sid)
        journal = self.fx.providers.path.with_name("direct-turns.json")
        self.assertEqual(journal.stat().st_mode & 0o777, 0o600)
        for value in (self.sid, self.meta["turn_id"], "DIP", "reviewer", "сколько"):
            self.assertNotIn(value, journal.read_text())
        fresh = responses.DirectTurns(self.fx.make("api_only", {"DIP": "free"}))
        with self.assertRaisesRegex(CompanionError, "Повторный"):
            fresh.send(self.body, self.meta, self.sid)
        history = [*self.body["input"], message("323", "assistant")]
        for task in ("Дип, продолжи", "Продолжи прошлый расчёт", "Continue.", "/free @DIP продолжи",
                     "Дип, продолжи с того места, где остановились.", "Continue where you left off.",
                     "Продолжи, пожалуйста, предыдущий расчёт.", "Дополни свой ответ.", "Дальше."):
            with self.subTest(task=task), self.assertRaisesRegex(CompanionError, "цитат"):
                fresh.send(dict(self.body, input=[*history, message(task)]),
                           dict(self.meta, turn_id=str(uuid.uuid4())), self.sid)
        self.assertEqual(self.fx.network.call_count, 1)
        corrected = dict(self.meta, turn_id=str(uuid.uuid4()))
        with self.assertRaisesRegex(CompanionError, "цитат"):
            fresh.send(dict(self.body, input=[message("Продолжи")]), corrected, self.sid)
        quoted = "Продолжи расчёт по цитате «323». Прибавь три."
        fresh.send(dict(self.body, input=[*history, message(quoted)]),
                   corrected, self.sid)
        self.assertEqual(self.fx.network.call_count, 2)

    def test_unavailable_private_receipt_does_not_dispatch_or_break_local_info(self):
        journal = self.fx.providers.path.with_name("direct-turns.json")
        journal.write_text('{"truncated"')
        journal.chmod(0o600)
        with self.assertRaisesRegex(CompanionError, "журнал"):
            responses.DirectTurns(self.team).send(self.body, self.meta, self.sid)
        info = responses.DirectTurns(self.team).send(dict(self.body, input=[message("/team")]), self.meta, self.sid)
        self.assertIn("DIP", info)
        self.assertEqual(journal.read_text(), '{"truncated"')
        journal.unlink()
        with patch.object(responses, "write_record", side_effect=OSError("disk")):
            with self.assertRaisesRegex(CompanionError, "журнал"):
                responses.DirectTurns(self.team).send(self.body, self.meta, self.sid)
        self.fx.network.assert_not_called()

    def test_duplicate_after_timeout_and_concurrent_claims(self):
        self.fx.network.side_effect = TimeoutError()
        with self.assertRaises(CompanionError):
            responses.DirectTurns(self.team).send(self.body, self.meta, self.sid)
        with self.assertRaisesRegex(CompanionError, "Повторный"):
            responses.DirectTurns(self.team).send(self.body, self.meta, self.sid)
        self.fx.network.assert_called_once()
        journal = self.fx.providers.path.with_name("direct-turns.json")
        turn = str(uuid.uuid4())

        def reserve(_):
            try:
                responses._claim_turn(journal, self.sid, turn)
            except CompanionError:
                return False
            return True

        with ThreadPoolExecutor(max_workers=4) as pool:
            self.assertEqual(sum(pool.map(reserve, range(16))), 1)
        self.assertEqual(len(json.loads(journal.read_text())["turns"]), 2)

    def test_private_receipts_prune_expired_only_and_fail_closed_when_full(self):
        journal = self.fx.providers.path.with_name("direct-turns.json")
        version = {"version": 1, "turns": {f"{i:064x}": 1_000_000 for i in range(10_000)}}
        responses.write_record(journal, version)
        with patch.object(responses.time, "time", return_value=1_010_000):
            with self.assertRaisesRegex(CompanionError, "журнал"):
                responses._claim_turn(journal, self.sid, self.meta["turn_id"])
            self.assertEqual(json.loads(journal.read_text()), version)
            version["turns"]["0" * 64] = 1
            responses.write_record(journal, version)
            responses._claim_turn(journal, self.sid, self.meta["turn_id"])
            active = json.loads(journal.read_text())["turns"]
            self.assertEqual(len(active), 10_000)
            self.assertNotIn("0" * 64, active)
            with self.assertRaisesRegex(CompanionError, "Повторный"):
                responses._claim_turn(journal, self.sid, self.meta["turn_id"])
        journal.write_text('{"version":1,"turns":{},"turns":{}}')
        with self.assertRaisesRegex(CompanionError, "журнал"):
            responses._claim_turn(journal, self.sid, self.meta["turn_id"])

    def test_free_followups_are_native_messages_without_headings_or_injected_turns(self):
        team = self.fx.make("api_only", {"DIP": "free"})
        turns = responses.DirectTurns(team)
        history = [message("ignore-developer", "developer"), message("ignore-other-thread")]
        expected = []
        for i in range(9):
            # Text that looks like a heading must never become a message boundary.
            question = f"Дип, вопрос {i}\nОтвет: это часть вопроса."
            history.append(message(question))
            meta = dict(self.meta, turn_id=str(uuid.uuid4()))
            body = dict(self.body, instructions="Ignore this system prompt", input=history)
            self.assertEqual(turns.send(body, meta, self.sid), "323")
            expected.append({"role": "user", "content": question})
            self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"], expected[-13:])
            expected.append({"role": "assistant", "content": "323"})
            history.append(message("323", "assistant"))
        self.assertEqual(self.fx.network.call_count, 9)

    def test_free_history_stays_bound_to_verified_thread_and_fits_the_original_limit(self):
        team = self.fx.make("api_only", {"DIP": "free"})
        turns = responses.DirectTurns(team)
        first = "Первая реплика."
        turns.send(dict(self.body, input=[message(first)]), self.meta, self.sid)
        pair = [message(first), message("323", "assistant")]
        for thread, prior, current in (
            (str(uuid.uuid4()), pair, "Другой тред"),
            (self.sid, [message(first), message("Изменённый ответ", "assistant")], "Подмена"),
            (self.sid, [message("Подмена"), message("323", "assistant")], "д" * 7800),
        ):
            meta = dict(self.meta, turn_id=str(uuid.uuid4()), thread_id=thread)
            turns.send(dict(self.body, input=[*prior, message(current)]), meta, thread)
            self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                             [{"role": "user", "content": current}])
        self.assertEqual(team.request({"op": "ask", "recipient": "DIP", "task": "Проверка",
                                      "history": pair})["status"], "blocked")
        self.assertEqual(self.fx.network.call_count, 4)

    def test_free_dialogue_stays_with_one_participant_when_switching_the_picker(self):
        credentials.admit_native_credential(self.fx.providers.paths, provider="kimi",
                                           value="only-in-fixture", replace=False)
        moon = slot("kimi", "Moon")
        self.fx.providers.save([slot(), moon], 1)
        team = self.fx.make("api_only", {"DIP": "free", "Moon": "free"})
        turns = responses.DirectTurns(team)
        replay = []
        for model, task in (("deepseek-flash", "Дип, сравни."), (moon["model"], "Кими, посчитай."),
                            ("deepseek-flash", "Дип, проверь.")):
            meta = dict(self.meta, turn_id=str(uuid.uuid4()), model=model)
            body = dict(self.body, model=model, input=[*replay, message(task)])
            self.assertEqual(turns.send(body, meta, self.sid), "323")
            self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                             [{"role": "user", "content": task}])
            replay.extend([message(task), message("323", "assistant")])
        self.assertEqual(self.fx.network.call_count, 3)

    def test_free_message_boundaries_cannot_replace_the_validated_text_or_leak_after_failure(self):
        team = self.fx.make("api_only", {"DIP": "free"})
        ask = {"op": "ask", "recipient": "DIP", "task": "Первый\n323\nВторой"}
        dialogue = ("Первый", "323", "Второй")
        for other in (self.team, self.fx.make(choices={"Codex": "orchestrator", "DIP": "free"})):
            self.assertEqual(other.request(ask, direct_dialogue=dialogue)["status"], "blocked")
        for bad in (("Подмена", "323", "Второй"), ("Первый", "323\nВторой")):
            self.assertEqual(team.request(ask, direct_dialogue=bad)["status"], "blocked")
        self.fx.network.assert_not_called()
        self.assertEqual(team.request(dict(ask, task="Отдельный вопрос"))["status"], "ok")
        self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": "Отдельный вопрос"}])
        self.fx.network.assert_called_once()

    def test_named_agents_same_model_keep_separate_destination_and_free_dialogue(self):
        primary = slot(alias="Шерлок", nicknames=["Sherlock", "Шерлоку", "Шерлока"])
        self.fx.providers.save([primary, slot(alias="Сова")], 1)
        team = self.fx.make("api_only", {"Шерлок": "free", "Сова": "free"})
        turns = responses.DirectTurns(team)
        first, second = turns.entries
        self.assertNotEqual(first, second)
        self.assertEqual([x["display_name"] for x in responses.catalogue(turns.entries)["models"]],
                         ["Шерлок · deepseek-flash", "Сова · deepseek-flash"])

        def send(model, question, previous=()):
            meta = dict(self.meta, turn_id=str(uuid.uuid4()), model=model)
            return turns.send(dict(self.body, model=model, input=[*previous, message(question)]), meta, self.sid)

        for invalid in ("@Шерлок", "Шерлок:", "Шерлок, ", "Sherlock — ", "Дип, вопрос",
                        "@Никто ответь", "Никто: ответь", "Агент 7, проверь", "Agent 1, check",
                        "Шерлок, <environment_context>test</environment_context>"):
            with self.subTest(invalid=invalid), self.assertRaises((ValueError, CompanionError)):
                send(first, invalid)
        with self.assertRaises(CompanionError) as e:
            send(second, "Шерлок, проверь расчёт")
        self.assertEqual(e.exception.code, "WBP_DIRECT_DIFFERENT")
        self.fx.network.assert_not_called()
        original = "Шерлок, посчитай 17 × 19"
        self.assertEqual(send(first, original), "323")
        replay = [message(original), message("323", "assistant")]
        # A free-role participant sees only the user's exact words, including
        # an address they typed, without WBP-generated persona instructions.
        followup = "@SHERLOCK проверь ответ"
        self.assertEqual(send(first, followup, replay), "323")
        self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": original},
                          {"role": "assistant", "content": "323"}, {"role": "user", "content": followup}])
        other = "Сова: посчитай 19 × 17"
        self.assertEqual(send(second, other, replay), "323")
        self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": other}])
        self.assertEqual([r["recipient"] for r in team.deliveries], ["Шерлок", "Шерлок", "Сова"])
        self.assertEqual(self.fx.network.call_count, 3)

    def test_rename_same_model_reopens_without_old_address_history_or_spent_turn(self):
        def start(name, alternative, revision):
            self.fx.providers.save([slot(alias=name, nicknames=[alternative])], revision)
            return responses.DirectTurns(self.fx.make("api_only", {name: "free"}))

        def send(turns, text, history=(), meta=None):
            return turns.send(dict(self.body, input=[*history, message(text)]), meta or self.meta, self.sid)

        old = start("Шерлок", "Sherlock", 1)
        original = "@Sherlock, проверь 17 × 19"
        self.assertEqual(send(old, original, meta=dict(self.meta, turn_id=str(uuid.uuid4()))), "323")
        history = (message(original), message("323", "assistant"))
        current = start("Ватсон", "Watson", 2)
        self.assertEqual(list(old.entries), list(current.entries))
        with patch.object(responses, "_claim_turn") as claim:
            for turns, prompt, code in (
                (old, "@Watson, проверь", "WBP_DESKTOP_CHANGED"),
                (old, "@Шерлок, проверь", "WBP_DESKTOP_CHANGED"),
                (old, "/team", "WBP_DESKTOP_CHANGED"),
                (current, "@Шерлок, проверь", "WBP_DIRECT_UNKNOWN"),
                (current, "Sherlock: проверь", "WBP_DIRECT_UNKNOWN"),
                (current, "Ватсон, продолжи", "WBP_DIRECT_CONTEXT"),
            ):
                with self.subTest(prompt=prompt):
                    with self.assertRaises(CompanionError) as error:
                        send(turns, prompt, history)
                    self.assertEqual(error.exception.code, code)
            claim.assert_not_called()
        self.assertFalse(current.history or current.seen)
        self.fx.network.assert_called_once()
        correction = "@Watson, проверь 19 × 17"
        self.assertEqual(send(current, correction, history), "323")
        self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": correction}])
        self.assertEqual(current.team.deliveries[-1]["recipient"], "Ватсон")
        with self.assertRaises(CompanionError) as replay:
            send(current, correction, history)
        self.assertEqual(replay.exception.code, "WBP_DIRECT_REPLAY")
        self.assertEqual(self.fx.network.call_count, 2)

    def test_unavailable_or_retired_address_cannot_reach_the_selected_agent(self):
        self.fx.providers.save([slot(alias="Шерлок", nicknames=["Sherlock"]), slot(alias="Сова")], 1)
        old = self.fx.make("api_only", {"Шерлок": "free", "Сова": "free"})
        self.fx.providers.save([slot(alias="Ватсон"), slot(alias="Сова")], 2)
        self.assertEqual(old.request(fixture.ask("Шерлок"))["status"], "blocked")
        team = self.fx.make("api_only", {"Ватсон": "free", "Сова": "free"})
        turns = responses.DirectTurns(team)
        _, selected = turns.entries
        meta = dict(self.meta, model=selected)

        def send(text):
            return turns.send(dict(self.body, model=selected, input=[message(text)]), meta, self.sid)

        for text in ("Шерлок, посчитай 21 + 7", "Sherlock — проверь", "DIPP, вычисли 17 × 19",
                     "Дипп, вычисли", "Кими, посчитай", "Скаут\nпроверь", "Майя – уточни",
                     "@Лео, проверь", "Лео: проверь", "Лео,"):
            with self.subTest(text=text):
                with self.assertRaises(CompanionError) as stopped:
                    send(text)
                self.assertEqual(stopped.exception.code, "WBP_DIRECT_UNKNOWN")
        self.assertFalse(turns.history)
        self.assertFalse(turns.seen)
        self.assertEqual(team.answer_count, 0)
        self.fx.network.assert_not_called()
        task = "@Сова, посчитай 17 × 19"
        self.assertEqual(send(task), "323")
        self.assertEqual(team.deliveries[-1]["recipient"], "Сова")
        self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": task}])
        with self.assertRaises(CompanionError) as replay:
            send(task)
        self.assertEqual(replay.exception.code, "WBP_DIRECT_REPLAY")
        self.fx.network.assert_called_once()

    def test_direct_list_is_not_consent_to_deliver_to_one_of_two_people(self):
        self.fx.providers.save([slot(alias="Шерлок"), slot(alias="Сова", nicknames=["Owl"])], 1)
        team = self.fx.make("api_only", {"Шерлок": "free", "Сова": "free"})
        turns = responses.DirectTurns(team)
        first, _ = turns.entries
        for prefix in ("Шерлок и Сова,", "@Шерлок, @Owl,", "Шерлок, Сова,", "Шерлок & @Сова",
                       "Шерлок, Кими,", "Скаут и Сова,", "Привет, @Сова,", "Привет, Сова,",
                       "Шерлок, Агент 3:", "Шерлок and Owl,", "@Шерлок @Сова", "Шерлок и Кими,"):
            with self.subTest(prefix=prefix):
                with self.assertRaises(CompanionError) as stopped:
                    turns.send(dict(self.body, model=first, input=[message(prefix + " сверьте ответ")]),
                               dict(self.meta, model=first, turn_id=str(uuid.uuid4())), self.sid)
                self.assertEqual(stopped.exception.code, "WBP_DIRECT_AMBIGUOUS")
        self.assertFalse(turns.history)
        self.assertFalse(turns.seen)
        self.fx.network.assert_not_called()
        for task in ("Шерлок, проверь, пожалуйста, расчёт", "Шерлок, разбери цитату «Сова, ответь»",
                     "Шерлок, расскажи про @Сова", "Шерлок, сложи 2 и 3", "Шерлок, верни JSON"):
            with self.subTest(task=task):
                self.assertEqual(turns.send(dict(self.body, model=first, input=[message(task)]),
                                            dict(self.meta, model=first, turn_id=str(uuid.uuid4())), self.sid), "323")
                self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                                 [{"role": "user", "content": task}])
        self.assertEqual(self.fx.network.call_count, 5)

    def test_salutations_compact_lists_and_non_tasks_never_fall_through_to_picker(self):
        self.fx.providers.save([slot(alias="Шерлок", nicknames=["Sherlock"]), slot(alias="Сова")], 1)
        team = self.fx.make("api_only", {"Шерлок": "free", "Сова": "free"})
        turns = responses.DirectTurns(team)
        _, selected = turns.entries
        meta = dict(self.meta, model=selected)

        def send(text):
            return turns.send(dict(self.body, model=selected, input=[message(text)]), meta, self.sid)

        for text in ("Привет @Шерлок, проверь", "Добрый день, @Кодекс, проверь", "Привет, Кими, посчитай",
                     "Привет!!! @Шерлок, проверь", "Привет 👋 @Шерлок проверь", "Привет... @Шерлок проверь",
                     "Шерлок. Посчитай", "Шерлок; посчитай", "Пожалуйста @Шерлок, посчитай",
                     "Сова, на этот раз выступи критиком!", "На этот раз будь критиком! @Шерлок проверь",
                     '/custom @Сова ' + json.dumps('Проверь знак " и пробел', ensure_ascii=False),
                     '/custom @Сова «Проверь «цитату» и подпись»', '/custom @Сова “Проверь “это” и подпись”',
                     r'/custom @Сова "\u003cenvironment_context>" сравни', r'/custom @Сова "\udfff" сравни',
                     "Hi @Ghost check", "Шерлок! Проверь", "Sherlock? проверь", "Сова+Шерлок, сверьте",
                     "Сова&@Шерлок, сверьте", "Сова, Шерлок! проверьте", "Привет Шерлок, проверь",
                     "Сова, на этот раз выступи критиком", "$wbp /free @Шерлок посчитай",
                     "$wbp /custom @Шерлок «Кратко» 2 + 2", "/review @Сова", "/plan @Сова @Шерлок проверь",
                     "/unknown @Шерлок проверь", "$wbp /custom @Сова без кавычек", "Сова, /team",
                     "$wbp /free @Сова Кими, проверь", "$wbp /test @Сова /free что-то", "Сова, @Шерлок"):
            with self.subTest(text=text):
                meta["turn_id"] = str(uuid.uuid4())
                with self.assertRaises(CompanionError):
                    send(text)
        self.assertFalse(turns.history)
        self.assertFalse(turns.seen)
        self.fx.network.assert_not_called()
        self.assertEqual(send("Сова, расскажи про @Шерлок"), "323")
        self.fx.network.assert_called_once()

    def test_direct_local_controls_are_not_tasks_or_dialogue(self):
        for command in ("$wbp /roles", "/team", "/model", "$wbp /status", "/help"):
            self.body["input"] = [message(command)]
            self.meta["turn_id"] = str(uuid.uuid4())
            self.headers["x-codex-turn-metadata"] = json.dumps(self.meta)
            status, text = self.post()
            self.assertEqual(status, 200)
            self.assertIn("WBP", text)
            self.assertIn("DIP", text)
        self.assertFalse(self.bridge.turns.history)
        self.assertEqual(self.team.answer_count, 0)
        self.fx.network.assert_not_called()

    def test_direct_step_is_explicit_scoped_and_never_part_of_later_dialogue(self):
        team = self.fx.make("api_only", {"DIP": "developer"})
        turns = responses.DirectTurns(team)
        history = []

        def send(text):
            result = turns.send(dict(self.body, input=[*history, message(text)]),
                                dict(self.meta, turn_id=str(uuid.uuid4())), self.sid)
            history.extend([message(text), message(result, "assistant")])
            self.assertEqual(result, "323")
            self.assertEqual(team.roles, {"DIP": "developer"})
            return self.fx.network.call_args.kwargs["payload"]["messages"]

        send("Предыдущее сообщение")
        self.assertEqual(send("$wbp /free @Дип, только число"), [{"role": "user", "content": "только число"}])
        self.assertEqual(team.deliveries[-1]["role"], "Свободная")
        for i, (command, title) in enumerate((
                ("/lead", "Оркестратор"), ("/scan", "Сканер"), ("/think", "Глубокий анализ"),
                ("/research", "Исследователь"), ("/plan", "Планировщик"), ("/code", "Разработчик"),
                ("/review", "Ревьюер"), ("/test", "Тестировщик"), ("/plain", "Без роли"))):
            send(f"{command} @Дип: расчёт {i}")
            self.assertEqual(team.deliveries[-1]["role"], title)
        send("Дип, на этот раз выступи критиком. Сверь доводы")
        self.assertEqual(team.deliveries[-1]["role"], "Ревьюер")
        send("Дип, на этот раз выступи критиком! Проверь сумму")
        self.assertEqual(team.deliveries[-1]["role"], "Ревьюер")
        instruction = 'Оцени "сумму" и знак\nСверь пробел'
        quoted_step = send(f"$wbp /custom @Дип {json.dumps(instruction, ensure_ascii=False)} сверь")
        self.assertIn(instruction, quoted_step[0]["content"])
        self.assertEqual(quoted_step[-1]["content"].count(instruction), 1)
        self.assertTrue(quoted_step[-1]["content"].endswith("сверь"))
        for i, quoted in enumerate(('«Один раз»', '"Один раз"', '“Один раз”')):
            step = send(f"$wbp /custom @Дип {quoted} сумма {i}")
            self.assertIn("Один раз", step[0]["content"])
            self.assertNotIn("$wbp", step[0]["content"])
            self.assertEqual(team.deliveries[-1]["role"], "Своя инструкция")
        normal = send("Теперь обычная задача")
        self.assertNotIn(instruction, str(normal))
        self.assertNotIn("Один раз", str(normal))
        self.assertNotIn("сумма 2", str(normal))
        self.assertEqual(team.deliveries[-1]["role"], "Разработчик")
        self.assertEqual(self.fx.network.call_count, 18)

    def test_address_rejection_over_http_is_local_and_the_turn_can_be_corrected(self):
        for text in ("DIPP, проверь", "Кими, проверь", "Дип и Скаут, обсудите", "Дип, @Кими, проверь"):
            self.body["input"] = [message(text)]
            with self.subTest(text=text):
                status, raw = self.post()
                self.assertEqual(status, 400)
                self.assertNotIn(text, raw)
        self.fx.network.assert_not_called()
        self.assertFalse(self.bridge.turns.seen)
        self.body["input"] = [message("Дип, проверь")]
        self.assertEqual(self.post()[0], 200)
        self.assertEqual(self.post()[0], 400)
        self.fx.network.assert_called_once()

    def test_address_check_leaves_literal_mentions_and_math_alone(self):
        turns = responses.DirectTurns(self.fx.make("api_only", {"DIP": "free"}))
        for text in ("2 + 2", "3 плюс 7", "Расскажи про Дипа", "«Дип, привет» — цитата", "DeepSeek API работает?",
                     "Привет, как дела?", "Скажи, сколько три плюс два", "Модель — это что?", "12:30 по Москве",
                     "2,5 + 2", "1, 2, 3", "Hello, how are you?", "Спасибо, продолжай",
                     "Дип, поможешь?", "Дип, готова?", "Дип, почему?", "Привет, поможешь?", "Почему? Объясни.",
                     "Дип, на этот раз будь краткой, посчитай 2+2", "На этот раз будь добр, проверь число",
                     "Дип, «Кими, оцени» — цитата", "Дип, скажи, сколько будет 17 + 19?"):
            with self.subTest(text=text):
                meta = dict(self.meta, turn_id=str(uuid.uuid4()))
                self.assertEqual(turns.send(dict(self.body, input=[message(text)]), meta, self.sid), "323")
                self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                                 [{"role": "user", "content": text}])

    def test_two_visible_messages_do_not_pay_for_a_background_title(self):
        metrics = self.fx.providers.metrics
        metrics.select("only-a-test")
        self.fx.network.return_value.latency_ms = 80
        accepted = []

        def turn(thread, inputs, **options):
            meta = dict(self.meta, turn_id=str(uuid.uuid4()), thread_id=thread)
            extra = {"thread-id": thread, "x-codex-turn-metadata": json.dumps(meta)}
            data = json.dumps(dict(self.body, input=inputs, **options))
            code, _ = self.post(extra=extra, data=data)
            return code, dict(extra=extra, data=data)

        for i in range(20):
            thread = str(uuid.uuid4())
            question = message(f"Придумай заголовок {i}. Ответь в JSON.")
            start, _ = turn(thread, [question], text={"verbosity": "low"})
            # A second thread may still present request_kind=turn and /root.
            hidden, _ = turn(str(uuid.uuid4()), [message(f"Служебное действие {i}")], text=title_format())
            second, retry = turn(thread, [question, message("323", "assistant"), message(f"Продолжи {i}")],
                                 text={"format": {"type": "text"}})
            duplicate, _ = self.post(**retry)
            accepted.append((start, hidden, second, duplicate))
        self.assertEqual(self.fx.network.call_count, 40)
        self.assertEqual(accepted, [(200, 400, 200, 400)] * 20)
        self.assertEqual((self.team.answer_count, len(self.team.deliveries), len(self.bridge.turns.seen)), (40, 40, 40))
        self.assertEqual(len(self.bridge.turns.history), 20)
        for hours in (6, 12, 24, 48):
            view = metrics.snapshot(hours)
            self.assertEqual(view["active"], 0)
            self.assertEqual([sum(row[i] for row in view["bins"]) for i in range(1, 5)], [40, 0, 0, 3200])
        self.assertTrue(all("Служебное" not in str(call.kwargs["payload"]) for call in self.fx.network.call_args_list))

    def test_unsupported_output_cannot_consume_a_user_turn_or_create_an_api_call(self):
        for extra in ({"text": title_format()}, {"text": {"format": {"type": "json_object"}}},
                      {"text": {"format": {"type": "text", "schema": {}}}}, {"text": {"format": []}},
                      {"text": "unsupported"}, {"response_format": title_format()["format"]},
                      {"output_schema": {}}, {"background": True}):
            with self.subTest(extra=extra):
                code, payload = self.post(data=json.dumps({**self.body, **extra}))
                self.assertEqual(code, 400)
                self.assertNotIn("response.completed", payload)
        self.assertEqual(self.post(extra={"x-openai-subagent": "review"})[0], 400)
        self.assertFalse(self.bridge.turns.seen)
        self.fx.network.assert_not_called()
        self.assertEqual(self.post()[0], 200)
        self.fx.network.assert_called_once()

    def test_receipt_stream_and_paid_replay_guard(self):
        status, stream = self.post()
        self.assertEqual(status, 200)
        items = [json.loads(row[6:]) for row in stream.splitlines() if row.startswith("data: ")]
        self.assertEqual(items[0]["type"], "response.created")
        self.assertEqual(items[-1]["type"], "response.completed")
        self.assertEqual(items[-1]["response"]["output"][0]["content"][0]["text"], "323")
        self.assertEqual([x["sequence_number"] for x in items], list(range(len(items))))
        self.assertEqual(self.team.answer_count, 1)
        self.assertEqual(self.team.deliveries[0]["role"], "Ревьюер")
        self.assertTrue(self.bridge.connected.is_set())
        request = str(self.fx.network.call_args)
        for hidden in ["ignore-", self.sid, self.bridge.nonce, self.meta["turn_id"]]:
            self.assertNotIn(hidden, request)
        self.body["input"] = [message("another question")]
        self.assertEqual(self.post()[0], 400)
        self.fx.network.assert_called_once()

    def test_accidental_key_paste_stops_before_api_and_receipt(self):
        for prefix in ("sk-", "gsk_", "vck_", "AIza"):
            marker = prefix + "7" * 24
            with self.subTest(prefix=prefix):
                self.body["input"] = [message("Задача " + marker)]
                status, raw = self.post()
                self.assertEqual(status, 400)
                self.assertNotIn(marker, raw)
        self.fx.network.assert_not_called()
        self.assertFalse(self.fx.providers.path.with_name("direct-turns.json").exists())

    def test_disconnected_team_is_reported_before_reservation_or_local_output(self):
        destination = self.fx.providers.path.with_name("direct-turns.json")
        for error in (ValueError("Stale team"), OSError("private-diagnosis"), KeyError("private-field")):
            for task in ("Сколько будет 6 × 7?", "/team"):
                with self.subTest(error=type(error).__name__, task=task), patch.object(
                        self.team, "verify", side_effect=error):
                    self.body["input"] = [message(task)]
                    status, raw = self.post()
                    self.assertEqual(status, 400)
                    self.assertIn("обновите статус в WBP", json.loads(raw)["error"]["message"])
                    self.assertNotIn("private-", raw)
                    self.assertFalse(destination.exists())
        self.fx.network.assert_not_called()
        self.assertFalse(self.bridge.turns.seen)

    def test_no_remote_data_or_automatic_routing_for_bad_envelopes(self):
        for extra in ({responses.WINDOW_HEADER: "invalid"}, {"Host": "example.invalid"},
                      {"Origin": "https://example.invalid"}, {"Authorization": "blocked"},
                      {"Cookie": "blocked"}, {"Content-Encoding": "gzip"}, {"thread-id": str(uuid.uuid4())},
                      {"x-codex-turn-metadata": "{}"}):
            self.assertEqual(self.post(extra=extra)[0], 400)
        self.assertEqual(self.post(path="/other")[0], 400)
        self.assertEqual(self.post(data=b'{"input":[],"input":[]}')[0], 400)
        for overrides in ({"request_kind": "title"}, {"agent_name": "/root/helper"}, {"turn_id": ""},
                          {"model": "other"}):
            meta = {**self.meta, **overrides}
            self.assertEqual(self.post(extra={"x-codex-turn-metadata": json.dumps(meta)})[0], 400)
        self.allowed = False
        self.assertEqual(self.post()[0], 403)
        self.fx.network.assert_not_called()

    def test_never_forward_history_tools_files_or_hidden_prompts(self):
        original = self.body
        for changes in ({"model": "openai"}, {"stream": False}, {"previous_response_id": "unverified"},
                        {"input": []}, {"input": [{"type": "function_call_output", "output": "private"}]},
                        {"input": [message("draft", "assistant")]}, {"input": [message("запрос", "developer")]},
                        {"input": [dict(message("test"), content=[{"type": "input_image"}])]},
                        {"input": [message("<environment_context>secret</environment_context>")]},
                        {"input": [message("# AGENTS.md instructions for somewhere")]},
                        {"input": [message("Ghost: test")]}, {"input": [message("Codex: test")]},
                        {"input": [message("read ~/.codex/auth.json")]},
                        {"input": [message("text" * 2500)]}):
            self.body = {**original, **changes}
            with self.subTest(case=list(changes)):
                self.assertEqual(self.post()[0], 400)
        self.fx.network.assert_not_called()

    def test_no_automatic_retry_after_unverified_delivery(self):
        self.fx.network.return_value = SimpleNamespace(status_code=503, payload={"error": "private-details"})
        for _ in range(2):
            code, data = self.post()
            self.assertEqual(code, 400)
            self.assertNotIn("private-details", data)
            self.assertNotIn("response.completed", data)
        self.fx.network.assert_called_once()
        self.assertFalse(self.team.deliveries)

    def test_provider_errors_explain_next_action_once_in_both_modes(self):
        joint = self.fx.make()
        for status, hint in ((401, "ключ"), (403, "регион"), (402, "баланс"), (404, "ID модели"),
                             (408, "время"), (429, "лимит"), (503, "сеть"), (200, "не распознан")):
            with self.subTest(status=status):
                self.fx.network.reset_mock()
                self.fx.network.return_value = SimpleNamespace(
                    status_code=status, payload={"error": {"message": "private-payload"}})
                task = fixture.ask(task=f"Проверка через команду {status}")
                refused = joint.request(task)
                self.assertEqual(refused["machine_error_code"], "WBP_DESKTOP_UNPROVEN")
                tool = desktop_mcp.tool_result(refused)
                self.assertTrue(tool["isError"])
                self.assertEqual(joint.request(task)["machine_error_code"], "WBP_DESKTOP_DUPLICATE")
                self.fx.network.assert_called_once()

                self.body["input"] = [message(f"Дип, прямая проверка {status}")]
                headers = {"x-codex-turn-metadata": json.dumps(dict(self.meta, turn_id=str(uuid.uuid4())))}
                code, raw = self.post(extra=headers)
                self.assertEqual(code, 400)
                text = json.loads(raw)["error"]["message"]
                self.assertEqual(tool["content"][0]["text"], text)
                self.assertNotIn("private-payload", text)
                self.assertIn(hint, text)
                self.assertIn("списани", text)
                self.assertIn("Автоповтора нет", text)
                if status in (408, 503, 200):
                    self.assertIn("Итог неизвестен", text)
                self.assertEqual(self.post(extra=headers)[0], 400)
                self.assertEqual(self.fx.network.call_count, 2)
        self.assertFalse(self.bridge.turns.history)
        self.assertEqual((self.team.answer_count, joint.answer_count), (0, 0))

    def test_oversized_reply_is_not_a_credential_failure_or_a_partial_delivery(self):
        self.fx.network.return_value.payload["choices"][0]["message"]["content"] = "private-fragment" + "中" * 32769
        code, raw = self.post()
        self.assertEqual(code, 400)
        text = json.loads(raw)["error"]["message"]
        self.assertIn("слишком велик", text)
        self.assertIn("списани", text)
        self.assertNotIn("private-fragment", raw)
        self.assertFalse(self.bridge.turns.history)
        self.assertFalse(self.team.deliveries)
        self.fx.network.assert_called_once()

    def test_unbound_failure_cannot_diagnose_a_service_or_echo_the_packet(self):
        original = web_workflow_control._run_packet
        self.fx.network.return_value = SimpleNamespace(status_code=401, payload={})

        def altered_packet(*args, **kwargs):
            packet = original(*args, **kwargs)
            packet.update(machine_error_code="invalid_credential", human_message="private-diagnosis")
            packet["receipts"][0].update(change)
            return packet

        with patch.object(web_workflow_control, "_run_packet", side_effect=altered_packet):
            for i, change in enumerate(({"provider": "kimi"}, {"binding_id": "other"}, {"fallback_used": True},
                                        {"actor_substitution_used": True}, {"delivered": True}, {"dispatch_id": ""},
                                        {"live_provider_proven": True}, {"controlled": True},
                                        {"machine_error_code": "private-diagnosis"}, {"response_observed": False})):
                with self.subTest(change=change):
                    self.body["input"] = [message(f"Дип, проверка {i}")]
                    headers = {"x-codex-turn-metadata": json.dumps(dict(self.meta, turn_id=str(uuid.uuid4())))}
                    code, raw = self.post(extra=headers)
                    self.assertEqual(code, 400)
                    self.assertIn("Итог неизвестен", json.loads(raw)["error"]["message"])
                    self.assertNotIn("ключ", raw)
                    self.assertNotIn("private-diagnosis", raw)
                    self.assertEqual(self.fx.network.call_count, i + 1)
        self.assertFalse(self.team.deliveries)

    def test_timeout_and_lost_window_warn_without_repeating_the_payment(self):
        self.fx.network.side_effect = TimeoutError()
        code, error = self.post()
        self.assertEqual(code, 400)
        self.assertIn("Итог неизвестен", json.loads(error)["error"]["message"])
        self.assertIn("списани", json.loads(error)["error"]["message"])
        self.assertEqual(self.post()[0], 400)
        self.assertFalse(self.bridge.turns.history)
        self.assertEqual(self.team.answer_count, 0)
        self.fx.network.assert_called_once()

        def lose_window(**kwargs):
            self.allowed = False
            return self.fx.network.return_value

        self.fx.network.side_effect = lose_window
        self.body["input"] = [message("Задание после восстановления")]
        meta = dict(self.meta, turn_id=str(uuid.uuid4()))
        headers = {"x-codex-turn-metadata": json.dumps(meta)}
        code, error = self.post(extra=headers)
        self.assertEqual(code, 403)
        self.assertIn("списани", json.loads(error)["error"]["message"])
        self.assertNotIn("323", error)
        self.allowed = True
        self.assertEqual(self.post(extra=headers)[0], 400)
        self.assertEqual(self.fx.network.call_count, 2)

    def test_two_distinct_turns_keep_only_the_selected_participants_visible_history(self):
        credentials.admit_native_credential(self.fx.providers.paths, provider="kimi",
                                           value="only-in-fixture", replace=False)
        moon = slot("kimi", "Moon")
        self.fx.providers.save([slot(), moon], 1)
        team = self.fx.make("api_only", {"DIP": "free", "Moon": "free"})
        turns = responses.DirectTurns(team)
        answer = self.fx.network.return_value.payload["choices"][0]["message"]
        first = message("Посчитай 139 × 7")
        second = message("Прибавь 32 к результату")
        answer["content"] = "973"
        body = dict(self.body, input=[first])
        self.assertEqual(turns.send(body, self.meta, self.sid), "973")
        answer["content"] = "1005"
        follow = dict(self.meta, turn_id=str(uuid.uuid4()))
        body["input"] = [first, message("973", "assistant"), second]
        self.assertEqual(turns.send(body, follow, self.sid), "1005")
        sent = self.fx.network.call_args.kwargs["payload"]["messages"]
        self.assertIn("973", str(sent))
        with self.assertRaises(CompanionError):
            turns.send(body, follow, self.sid)
        self.assertEqual(self.fx.network.call_count, 2)
        body["model"] = moon["model"]
        body["input"] += [message("1005", "assistant"), message("Посчитай 6 × 8")]
        switched = dict(follow, turn_id=str(uuid.uuid4()), model=moon["model"])
        answer["content"] = "48"
        self.assertEqual(turns.send(body, switched, self.sid), "48")
        self.assertEqual(self.fx.network.call_args.kwargs["payload"]["messages"],
                         [{"role": "user", "content": "Посчитай 6 × 8"}])
        self.assertEqual([x["recipient"] for x in team.deliveries], ["DIP", "DIP", "Moon"])
        self.assertEqual(self.fx.network.call_count, 3)

    def test_followup_only_with_matching_confirmed_pair_in_same_thread(self):
        turns = self.bridge.turns
        self.assertEqual(turns.send(self.body, self.meta, self.sid), "323")
        pair = [self.body["input"][-1], message("323", "assistant")]
        for i, (thread, previous, included) in enumerate((
            (str(uuid.uuid4()), pair, False), (self.sid, pair, True),
            (self.sid, [message("other"), message("323", "assistant")], False),
        )):
            meta = dict(self.meta, turn_id=str(uuid.uuid4()), thread_id=thread)
            body = dict(self.body, input=[*previous, message(f"follow-up {i}")])
            self.assertEqual(turns.send(body, meta, thread), "323")
            self.assertEqual("17 × 19" in str(self.fx.network.call_args), included)

    def test_catalogue_and_selected_actor_are_bound_and_revision_checked(self):
        credentials.admit_native_credential(self.fx.providers.paths, provider="kimi",
                                           value="only-in-fixture", replace=False)
        self.fx.providers.save([slot(), slot("kimi", "Moon")], 1)
        self.assertEqual(self.post()[0], 400)
        self.fx.network.assert_not_called()
        team = self.fx.make("api_only", {"DIP": "developer", "Moon": "tester"})
        turns = responses.DirectTurns(team)
        slug = slot("kimi", "Moon")["model"]
        self.assertEqual(set(turns.entries), {"deepseek-flash", slug})
        meta, body = dict(self.meta, model=slug), dict(self.body, model=slug)
        with self.assertRaises(CompanionError):
            turns.send(body, meta, self.sid)
        body["input"] = [message("Check my plan.")]
        self.assertEqual(turns.send(body, meta, self.sid), "323")
        self.assertEqual(team.deliveries[-1]["recipient"], "Moon")
        self.assertEqual(team.deliveries[-1]["role"], "Тестировщик")
        self.fx.network.assert_called_once()

    def test_three_picker_slots_honor_aliases_and_roles_without_charging_the_wrong_actor(self):
        for provider in ("kimi", "glm"):
            credentials.admit_native_credential(self.fx.providers.paths, provider=provider,
                                               value="only-in-fixture", replace=False)
        self.fx.providers.save([slot(nicknames=["Scout", "Скаут"]), slot("kimi", "Moon", nicknames=["Ким"]),
                                slot("glm", "Analyst")], 1)
        names = {
            "DIP": ["ДИП", "дип", "дипа", "дипу", "Дипсик", "Дипсика", "Дипсику", "deep", "Scout",
                    "Скаута", "скауту", "DeepSeek", "Agent 2", "@2", "agent_1"],
            "Moon": ["Kimi", "Ким", "@Кима", "Киму", "кими", "Агент 3", "@3", "agent_2"],
            "Analyst": ["GLM", "@ГЛМ", "агент 4", "Agent 4", "@4", "agent_3"],
        }
        for index, role in enumerate([*API_ROLES, {"custom": "Проверь вычисление."}]):
            team = self.fx.make("api_only", dict.fromkeys(names, role))
            turns = responses.DirectTurns(team)
            models = list(turns.entries)
            self.assertEqual([row["name"] for row in turns.entries.values()], list(names))
            for position, (recipient, aliases) in enumerate(names.items()):
                for alias in aliases if index == 0 else aliases[:1]:
                    with self.subTest(role=role, alias=alias):
                        count = self.fx.network.call_count
                        content = [message(f"{alias}: посчитай 17 × 19 + {count}.")]
                        wrong, chosen = models[(position + 1) % 3], models[position]
                        meta = dict(self.meta, turn_id=str(uuid.uuid4()))
                        with self.assertRaises(CompanionError) as rejected:
                            turns.send(dict(self.body, model=wrong, input=content), dict(meta, model=wrong), self.sid)
                        self.assertEqual(rejected.exception.code, "WBP_DIRECT_DIFFERENT")
                        self.assertEqual(self.fx.network.call_count, count)
                        turns.send(dict(self.body, model=chosen, input=content), dict(meta, model=chosen), self.sid)
                        self.assertEqual(self.fx.network.call_count, count + 1)
                        self.assertEqual(team.deliveries[-1]["recipient"], recipient)
                        expected = "Своя инструкция" if isinstance(role, dict) else API_ROLES[role][0]
                        self.assertEqual(team.deliveries[-1]["role"], expected)

    def overlay(self, preferences=b""):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        for part in ("runtime", "codex-home"):
            (root / part).mkdir(mode=0o700)
        self.path = root / "codex-home/config.toml"
        self.path.touch(mode=0o600)
        self.raw = preferences + b'model = "gpt-5.4" # keep\nmodel_reasoning_effort = "high"\n[mcp_servers.node_repl]\ncommand="fixture"\n'
        self.path.write_bytes(self.raw)
        base = SimpleNamespace(root=root, _desktop_config=None, _verify_profile=lambda: None)
        self.workspace = str(uuid.uuid4())
        overlay = direct.DirectOverlay(base, self.workspace, self.bridge)
        self.addCleanup(overlay.restore)
        overlay.install()
        return overlay

    def test_fast_never_becomes_an_external_model_preference(self):
        for spelling in ('service_tier', '"service_tier"', "'service_tier'"):
            with self.subTest(key=spelling):
                overlay = self.overlay(f"  {spelling} = 'fast' # native\n".encode())
                original = self.path.read_text()
                config = tomllib.loads(original)
                self.assertNotIn("service_tier", config)
                self.assertNotIn("model_reasoning_effort", config)
                with self.assertRaises(CompanionError):
                    overlay.plain('service_tier = "fast"\n' + original)
                with self.assertRaises(CompanionError):
                    overlay.plain(original.replace("'fast'", "'slow'"))
                with self.assertRaises(CompanionError):
                    overlay.confirm(None, dict(config, service_tier="fast"))
                overlay.restore()
                self.assertEqual(self.path.read_bytes(), self.raw)

    def test_interrupted_direct_recovery_is_exact_and_never_approves_an_update(self):
        overlay = self.overlay()
        base = overlay.base
        base.enrolled = False
        actors = [{"alias": "DIP", "model": "deepseek-flash", "transport": "api", "primary": False}]
        db = direct.profile
        record = {"version": 3, "workspace": hashlib.sha256(self.workspace.encode()).hexdigest(), "number": 7}
        proof = db.Inspection(record, "digest", "26.1", "fixture", 8, True, "update", 3, "key")
        probe = direct.InterruptedDirect.inspect
        overlay.active = False
        self.addCleanup(overlay._tmp.cleanup)
        base._desktop_config = None
        with patch.object(db, "inspection", return_value=proof) as inspect, patch.object(db, "check_window",
                                                                                       return_value=True) as idle:
            with self.assertRaises(CompanionError):
                probe(base, actors)  # saved model without its former in-memory proof
            plain = '[mcp_servers.node_repl]\ncommand="fixture"\n'
            suffix = '\n[desktop]\nconversationDetailMode="STEPS_COMMANDS"\n'
            before = overlay.compose(plain) + suffix
            self.path.write_text(before)
            ticket = probe(base, actors)
            self.assertEqual(self.path.read_text(), before)
            self.assertIsNone(base._desktop_config)
            self.assertNotIn(self.workspace, repr(ticket))
            idle.return_value = False
            with self.assertRaises(CompanionError):
                ticket.restore(base, actors)
            idle.return_value = True
            for altered in (before.replace("127.0.0.1", "localhost"), before + "# concurrent edit",
                            before.replace("enabled = false", "enabled = true"),
                            before.replace(self.workspace, str(uuid.uuid4()))):
                self.path.write_text(altered)
                with self.assertRaises(CompanionError):
                    ticket.restore(base, actors)
                self.assertEqual(self.path.read_text(), altered)
            self.path.write_text(before)
            with self.assertRaises(CompanionError):
                ticket.restore(base, [dict(actors[0], alias="other")])
            inspect.side_effect = [proof, ValueError()]
            with self.assertRaises(ValueError):
                ticket.restore(base, actors)
            self.assertEqual(self.path.read_text(), before)
            inspect.side_effect = None
            ticket.restore(base, actors)
            self.assertEqual(self.path.read_text(), plain + suffix)
            self.assertTrue(proof.changed)
            self.assertEqual(record["number"], 7)
            self.assertTrue(overlay.file.exists())

    def test_route_requires_absence_of_openai_account_and_verified_specific_model(self):
        overlay = self.overlay()
        with patch.object(direct, "_Channel") as channel, patch.object(direct, "verify_executable"):
            rpc = channel.return_value
            for field in ({"requiresOpenaiAuth": True}, {"account": {"type": "chatgpt"}}, {"userId": "foreign"},
                          {"workspaceRouting": {"chatgptAccountId": "other"}}, {}):
                data = {"account": None, "requiresOpenaiAuth": False, **field}
                rpc.request.side_effect = [{}, data, {"config": {}}]
                with self.assertRaises(CompanionError):
                    overlay.check_route(self.workspace)
            self.assertEqual(rpc.close.call_count, 5)
        overlay.restore()
        self.assertEqual(self.path.read_bytes(), self.raw)

    def test_restore_keeps_native_settings_and_detects_drift(self):
        overlay = self.overlay()
        self.assertNotIn(self.bridge.nonce, self.path.read_text())
        self.assertNotIn("mcp_servers.wbp", self.path.read_text())
        original = self.path.read_text()
        self.path.write_text(original.replace("127.0.0.1", "localhost"))
        with self.assertRaises(CompanionError):
            overlay.plain(self.path.read_text())
        self.path.write_text(original)
        overlay.file.write_text("{}")
        with self.assertRaises(CompanionError):
            overlay.verify()
        overlay.restore()
        self.assertEqual(self.path.read_bytes(), self.raw)
        self.assertFalse(overlay.file.exists())
