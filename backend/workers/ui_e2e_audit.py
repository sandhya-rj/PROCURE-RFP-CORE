"""Run end-to-end UI audit: frontend trigger, API capture, and render validation."""

from __future__ import annotations

import asyncio
import json
import time
from urllib.parse import urlparse

from playwright.async_api import async_playwright


FRONTEND_URL = "http://localhost:3000"
BACKEND_URL = "http://localhost:8000"


async def run_ui_audit(query: str = "cyber security") -> dict:
    out = {
        "ui_api_call": {},
        "ui_render": {},
        "trace": {},
    }

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        page = await browser.new_page()

        unique = str(int(time.time()))
        email = f"uiaudit_{unique}@example.com"
        password = "UiAuditPass123!"
        signup_resp = await page.request.post(
            f"{BACKEND_URL}/api/auth/signup",
            data={
                "name": f"UI Audit {unique}",
                "email": email,
                "password": password,
            },
        )
        if signup_resp.status not in (200, 201):
            raise RuntimeError(f"Auth bootstrap failed: {signup_resp.status} {await signup_resp.text()}")

        api_requests: list[dict] = []

        def on_request(req) -> None:
            if "/api/" in req.url:
                api_requests.append(
                    {
                        "url": req.url,
                        "method": req.method,
                        "post_data": req.post_data,
                    }
                )

        page.on("request", on_request)

        await page.goto(FRONTEND_URL, wait_until="domcontentloaded")
        signed_in_count = await page.locator("text=signed_in_as:").count()
        if signed_in_count == 0:
            auth_section = page.locator("section").filter(has_text="User Access").first
            auth_form = auth_section.locator("form").first
            await auth_form.locator("input[placeholder='Email']").fill(email)
            await auth_form.locator("input[placeholder='Password']").fill(password)
            await auth_form.evaluate("form => form.requestSubmit()")
            await page.wait_for_selector("p:has-text('signed_in_as:')", timeout=120000)

        await page.locator("textarea").first.fill(query)

        async with page.expect_response(
            lambda r: "/api/query/run" in r.url or "/api/agent/run" in r.url,
            timeout=120000,
        ) as api_resp_info:
            await page.get_by_role("button", name="Run Full Pipeline").click()
        api_resp = await api_resp_info.value
        api_json = await api_resp.json()

        endpoint_called = None
        payload_sent = None
        for item in reversed(api_requests):
            if "/api/query/run" in item["url"] or "/api/agent/run" in item["url"]:
                endpoint_called = urlparse(item["url"]).path
                payload_sent = item["post_data"]
                break

        await page.wait_for_selector("button:has-text('Pursue')", timeout=120000)
        opp_cards = page.locator("article:has(button:has-text('Pursue'))")
        count = await opp_cards.count()

        fields_present = True
        sampled: list[dict] = []
        max_check = min(5, count)
        for index in range(max_check):
            card = opp_cards.nth(index)
            title = (await card.locator("h3").first.inner_text()).strip()
            agency = (await card.locator("p.text-sm.text-slate-600").first.inner_text()).strip()
            decision = (await card.locator("span.rounded-full").first.inner_text()).strip()
            match_score = (await card.locator("p.text-3xl").first.inner_text()).strip()

            await card.get_by_role("button", name="Expand details").click()
            source_line = (await card.locator("p:has-text('source_url:')").first.inner_text()).strip()
            source_url = source_line.split("source_url:", 1)[-1].strip() if "source_url:" in source_line else ""

            if not (title and agency and decision and match_score and source_url):
                fields_present = False

            sampled.append(
                {
                    "title": title,
                    "agency": agency,
                    "decision": decision,
                    "match_score": match_score,
                    "source_url": source_url,
                }
            )

        run_payload = api_json.get("pipeline_run", api_json) if isinstance(api_json, dict) else {}
        opportunities = run_payload.get("opportunities") or []

        out["ui_api_call"] = {
            "endpoint_called": endpoint_called,
            "payload_sent": payload_sent,
            "status_code": api_resp.status,
        }

        out["ui_render"] = {
            "opportunities_visible": count > 0,
            "count": count,
            "fields_present": fields_present,
            "sampled_cards": sampled,
        }

        out["trace"] = {
            "query_received": query,
            "opportunities_fetched_from_db": len(opportunities),
            "match_engine_called": any("match_score" in item for item in opportunities),
            "decision_engine_called": any("decision" in item for item in opportunities),
            "response_sent": api_resp.status == 200,
        }

        await browser.close()

    return out


if __name__ == "__main__":
    print(json.dumps(asyncio.run(run_ui_audit("cyber security")), indent=2))
