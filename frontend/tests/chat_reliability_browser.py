"""Dalila browser regressions with every chat/voice request intercepted.

Run against the Vite development server (no backend writes):
    python -m unittest discover -s frontend/tests -p '*_browser.py' -v
Requires the existing Python Playwright installation and Microsoft Edge.
Set DALILA_FRONTEND_URL to use a different frontend port.
"""

import asyncio
import json
import os
import unittest

from playwright.async_api import async_playwright, expect


BASE = os.environ.get("DALILA_FRONTEND_URL", "http://localhost:5173")


class ChatReliabilityBrowserTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.playwright = await async_playwright().start()
        self.browser = await self.playwright.chromium.launch(channel="msedge", headless=True)
        self.context = await self.browser.new_context(viewport={"width": 1440, "height": 1050})
        self.calls = []
        self.tts_calls = []
        self.errors = []
        self.fail_next = False
        self.delay_next = None
        self.reply = {
            "message": "What will your business produce or do?",
            "detected_lang": "en",
            "reply_lang": "en",
            "script": "latin",
            "zones": [],
            "choices": [],
            "reply_id": "test_reply",
        }

        async def chat(route):
            self.calls.append(route.request.post_data_json)
            reply = dict(self.reply)
            delay = self.delay_next
            self.delay_next = None
            if delay:
                await delay.wait()
            if self.fail_next:
                self.fail_next = False
                await route.fulfill(status=503, json={"detail": "Simulated transport failure"})
                return
            await route.fulfill(
                content_type="text/event-stream",
                body="event: done\ndata: " + json.dumps(reply) + "\n\n",
            )

        async def api(route):
            if "/api/voice/tts" in route.request.url:
                self.tts_calls.append(route.request.post_data_json)
                await route.fulfill(json={"ok": False})
            elif "/api/zones/901" in route.request.url:
                await route.fulfill(json={
                    "code_zone": 901, "zone_name_fr": "Test selected property",
                    "governorate_fr": "Sfax", "zone_show": 1,
                    "prix_m2_dt": 60, "lots": [], "commodities": [],
                    "available_lots_count": 0, "total_lots_count": 0,
                })
            else:
                await route.fulfill(json={"zones": [], "governorates": [], "sources": []})

        # Never let browser regressions qualify real clients or call real speech providers.
        await self.context.route("**/carte/chatbot**", chat)
        await self.context.route("**/api/**", api)
        await self.context.add_init_script("""
            localStorage.setItem('dalila.lang', JSON.stringify('en'));
            localStorage.setItem('dalila.autoRead', '0');
        """)
        self.page = await self.context.new_page()
        self.page.on("pageerror", lambda error: self.errors.append(str(error)))

    async def asyncTearDown(self):
        await self.browser.close()
        await self.playwright.stop()
        self.assertEqual(self.errors, [], "Browser must not raise JavaScript errors")

    async def open_chat(self):
        await self.page.goto(BASE + "/#/chat")
        self.field = self.page.get_by_role("textbox", name="Type your question…")
        await self.field.wait_for()

    async def send(self, text):
        await self.field.fill(text)
        await self.page.get_by_role("button", name="Send", exact=True).click()

    async def test_retry_reuses_the_request_without_duplicating_the_user_turn(self):
        await self.open_chat()
        self.fail_next = True
        await self.send("I want to start a project")
        await self.page.get_by_role("button", name="Retry", exact=True).click()
        await self.page.get_by_text(self.reply["message"], exact=True).wait_for()
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[0], self.calls[1], "Retry must preserve the idempotency key and request")
        await expect(self.page.get_by_text("I want to start a project", exact=True)).to_have_count(1)

    async def test_retry_survives_reload_without_changing_the_request(self):
        await self.open_chat()
        self.fail_next = True
        await self.send("I need help qualifying my project")
        await self.page.get_by_role("button", name="Retry", exact=True).wait_for()
        await self.page.reload()
        await self.page.get_by_role("button", name="Retry", exact=True).click()
        await self.page.get_by_text(self.reply["message"], exact=True).wait_for()
        self.assertEqual(self.calls[0], self.calls[1], "Reload must not turn a retry into another sales event")
        await expect(self.page.get_by_text("I need help qualifying my project", exact=True)).to_have_count(1)

    async def test_retry_respects_withdrawn_insights_consent(self):
        await self.open_chat()
        self.fail_next = True
        await self.send("Help me prepare a project")
        await self.page.get_by_role("button", name="Retry", exact=True).wait_for()
        await self.page.locator("details summary").click()
        await self.page.locator("details").get_by_role("checkbox").uncheck()
        await self.page.get_by_role("button", name="Retry", exact=True).click()
        await self.page.get_by_text(self.reply["message"], exact=True).wait_for()
        self.assertTrue(self.calls[0]["contexte"]["analytics_consent"])
        self.assertFalse(self.calls[1]["contexte"]["analytics_consent"])
        self.assertNotEqual(self.calls[0]["contexte"]["request_id"], self.calls[1]["contexte"]["request_id"])
        self.assertEqual(self.calls[0]["history"], self.calls[1]["history"])
        await expect(self.page.get_by_text("Help me prepare a project", exact=True)).to_have_count(1)

    async def test_an_older_failed_turn_cannot_be_retried_after_a_new_message(self):
        await self.open_chat()
        self.fail_next = True
        await self.send("First unsuccessful question")
        await self.page.get_by_role("button", name="Retry", exact=True).wait_for()
        await self.send("Let me ask a different question instead")
        await self.page.get_by_text(self.reply["message"], exact=True).wait_for()
        await expect(self.page.get_by_role("button", name="Retry", exact=True)).to_be_disabled()
        stored = await self.page.evaluate("JSON.parse(localStorage.getItem('dalila.sessions'))")
        errors = [m for s in stored for m in s["messages"] if m.get("error")]
        self.assertEqual(len(errors), 1)
        self.assertNotIn("retry_request", errors[0], "An old disabled retry must not retain duplicated request history")

    async def test_reloading_an_interrupted_reply_recovers_its_original_request(self):
        request = {"message": "I need help with a project", "history": [], "lang": "auto",
                   "contexte": {"session_id": "interrupted_session", "request_id": "original_request", "analytics_consent": True}}
        stored = [{"id": "interrupted_session", "title": "Interrupted project", "updatedAt": 100, "messages": [
            {"id": "interrupted_user", "role": "user", "content": request["message"], "ts": 100},
            {"id": "interrupted_bot", "role": "assistant", "content": "Partial reply", "streaming": True,
             "retry": request["message"], "retry_request": request, "ts": 101},
        ]}]
        await self.context.add_init_script("localStorage.setItem('dalila.currentSession', 'interrupted_session');"
                                           + "localStorage.setItem('dalila.sessions', " + json.dumps(json.dumps(stored)) + ");")
        await self.open_chat()
        await self.page.get_by_text("The reply was interrupted. You can retry.", exact=True).wait_for()
        await self.page.get_by_role("button", name="Retry", exact=True).click()
        await self.page.get_by_text(self.reply["message"], exact=True).wait_for()
        self.assertEqual(self.calls, [request])
        await expect(self.page.get_by_text(request["message"], exact=True)).to_have_count(1)

    async def test_cancelled_reply_cannot_overwrite_another_conversation(self):
        await self.open_chat()
        self.reply["message"] = "An old reply that must never appear"
        gate = asyncio.Event()
        self.delay_next = gate
        await self.send("A delayed project question")
        for _ in range(20):
            if self.calls:
                break
            await self.page.wait_for_timeout(25)
        self.assertEqual(len(self.calls), 1)
        await self.page.get_by_role("button", name="New", exact=True).click()
        self.reply["message"] = "A reply in the newly selected conversation"
        await self.send("A fresh project question")
        await self.page.get_by_text(self.reply["message"], exact=True).wait_for()
        gate.set()
        await self.page.wait_for_timeout(100)
        await expect(self.page.get_by_text("An old reply that must never appear", exact=True)).to_have_count(0)
        await expect(self.page.get_by_text("A fresh project question", exact=True)).to_have_count(1)
        self.assertNotEqual(self.calls[0]["contexte"]["session_id"], self.calls[1]["contexte"]["session_id"])
        await self.page.get_by_role("button", name="History", exact=True).click()
        await self.page.get_by_role("button", name="A delayed project question", exact=False).click()
        await self.page.get_by_text("The reply was interrupted. You can retry.", exact=True).wait_for()
        await self.page.get_by_role("button", name="Retry", exact=True).click()
        await self.page.get_by_text(self.reply["message"], exact=True).wait_for()
        self.assertEqual(self.calls[0], self.calls[2], "Cancellation recovery must retry the original turn")

    async def test_switching_conversations_cannot_send_another_conversations_property(self):
        await self.context.add_init_script("""
            localStorage.setItem('dalila.currentSession', 'first_session');
            localStorage.setItem('dalila.sessions', JSON.stringify([
                {id:'first_session',title:'First conversation',updatedAt:100,messages:[
                    {id:'first_user',role:'user',content:'First conversation message',ts:100}
                ]},
                {id:'second_session',title:'Second conversation',updatedAt:200,messages:[
                    {id:'second_user',role:'user',content:'Second conversation message',ts:200}
                ]}
            ]));
        """)
        await self.page.goto(BASE + "/#/terrains/zone/901")
        await self.page.get_by_role("button", name="Ask Dalila", exact=True).first.click()
        panel = self.page.get_by_role("dialog", name="Dalila")
        self.field = panel.get_by_role("textbox", name="Type your question…")
        await self.send("Explain this property")
        await self.page.get_by_text(self.reply["message"], exact=True).wait_for()
        self.assertEqual(self.calls[-1]["contexte"]["property"]["zoneId"], 901)
        await panel.get_by_role("button", name="History", exact=True).click()
        await panel.get_by_role("button", name="Second conversation", exact=False).click()
        await self.send("I want to start an unrelated project")
        await self.page.get_by_text(self.reply["message"], exact=True).wait_for()
        self.assertNotIn("property", self.calls[-1]["contexte"])
        self.assertNotIn("zone", self.calls[-1]["contexte"])
        self.assertEqual(self.calls[-1]["contexte"]["session_id"], "second_session")

    async def test_replay_uses_the_actual_reply_language(self):
        self.reply.update(message="I can help you in English.", detected_lang="ru", reply_lang="en")
        await self.open_chat()
        await self.send("Помогите начать проект")
        await self.page.get_by_role("button", name="Listen", exact=True).click()
        # Request interception runs asynchronously after the click.
        for _ in range(20):
            if self.tts_calls:
                break
            await self.page.wait_for_timeout(25)
        self.assertTrue(self.tts_calls)
        self.assertEqual(self.tts_calls[-1]["lang"], "en")

    async def test_composing_enter_does_not_send_an_unfinished_word(self):
        await self.open_chat()
        await self.field.fill("我想创建项目")
        await self.field.dispatch_event("keydown", {"key": "Enter", "code": "Enter", "isComposing": True, "keyCode": 229})
        await self.page.wait_for_timeout(150)
        self.assertEqual(self.calls, [], "IME confirmation is not a submit action")
        await expect(self.field).to_have_value("我想创建项目")
        await self.field.press("Enter")
        await self.page.get_by_text(self.reply["message"], exact=True).wait_for()
        self.assertEqual(self.calls[-1]["message"], "我想创建项目")

    async def test_clarification_choices_are_exact_and_do_not_create_area_defaults(self):
        self.reply.update(
            message="شنوة باش تعمل ولا تصنع في مشروعك؟\n[[CHOIX:صناعة]][[CHOIX:مازلت موش متأكد]]",
            detected_lang="tn", reply_lang="tn", script="arabic", rtl=True,
            choices=["صناعة", "مازلت موش متأكد"],
        )
        await self.open_chat()
        await self.send("نحب نعمل projet.")
        await self.page.get_by_role("button", name="مازلت موش متأكد", exact=True).wait_for()
        await expect(self.page.get_by_role("button", name="صناعة", exact=True)).to_have_count(1)
        self.assertNotIn("3000", await self.page.get_by_role("region", name="Dalila").inner_text())
        self.assertNotIn("property", self.calls[0]["contexte"])
        self.reply.update(message="نجموا نبدؤوا بفكرة المشروع. شنوّة المنتوج اللي تحب تخرّجو؟", choices=[])
        await self.page.get_by_role("button", name="مازلت موش متأكد", exact=True).click()
        await self.page.get_by_text(self.reply["message"], exact=True).wait_for()
        self.assertEqual(self.calls[-1]["message"], "مازلت موش متأكد")
        await expect(self.page.get_by_role("button", name="صناعة", exact=True)).to_be_disabled()


if __name__ == "__main__":
    unittest.main()
