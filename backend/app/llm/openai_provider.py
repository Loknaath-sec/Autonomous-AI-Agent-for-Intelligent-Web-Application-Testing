import json
from typing import Any

import httpx
from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.llm.base import LLMProvider


class OpenAICompatibleProvider(LLMProvider):
    def __init__(self, api_key: str | None = None, base_url: str | None = None):
        self.api_key = api_key or get_settings().openai_api_key
        self.base_url = base_url or "https://api.openai.com/v1"
        self.client = httpx.Client(timeout=30.0)

    def generate(self, prompt: str, response_model: type[BaseModel] | None = None, **kwargs: Any) -> Any:
        if not self.api_key:
            if kwargs.get("allow_fallback", True):
                return self._generate_fallback(prompt, response_model)
            raise ValueError("OPENAI_API_KEY is not configured.")

        payload = {
            "model": kwargs.get("model", "gpt-4o-mini"),
            "messages": [{"role": "user", "content": prompt}],
            "temperature": kwargs.get("temperature", 0.2),
        }
        if response_model is not None:
            payload["response_format"] = {"type": "json_schema", "json_schema": {"name": "response", "schema": response_model.model_json_schema()}}

        headers = {"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"}
        response = self.client.post(f"{self.base_url}/chat/completions", headers=headers, json=payload)
        response.raise_for_status()
        data = response.json()
        content = data["choices"][0]["message"]["content"]
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            return content

        if response_model is not None:
            return self.validate(parsed, response_model)
        return parsed

    def validate(self, payload: Any, response_model: type[BaseModel]) -> BaseModel:
        try:
            return response_model.model_validate(payload)
        except ValidationError:
            fallback = self._safe_parse(payload)
            if fallback is None:
                raise ValueError("LLM output could not be safely parsed.")
            try:
                return response_model.model_validate(fallback)
            except ValidationError as exc:
                raise ValueError("LLM output failed validation after safe parsing.") from exc

    def _safe_parse(self, payload: Any) -> Any:
        if isinstance(payload, dict):
            return payload
        if isinstance(payload, str):
            try:
                return json.loads(payload)
            except json.JSONDecodeError:
                return None
        return None

    def _generate_fallback(self, prompt: str, response_model: type[BaseModel] | None) -> Any:
        prompt_lower = prompt.lower()
        if response_model is not None and response_model.__name__ == "PlannerPlan":
            from app.llm.schemas import PlannerPlan, PlannerTask
            if "login" in prompt_lower:
                tasks = [
                    PlannerTask(id=1, description="Navigate to login page", type="navigation", expected_result="Login page displayed", dependencies=[], risk_level="low"),
                    PlannerTask(id=2, description="Fill email input", type="input", expected_result="Email entered", dependencies=[1], risk_level="low"),
                    PlannerTask(id=3, description="Fill password input", type="input", expected_result="Password entered", dependencies=[2], risk_level="low"),
                    PlannerTask(id=4, description="Click login submit button", type="action", expected_result="Form submitted", dependencies=[3], risk_level="medium"),
                    PlannerTask(id=5, description="Verify authentication response", type="assertion", expected_result="User authenticated or error message shown", dependencies=[4], risk_level="low"),
                ]
                return PlannerPlan(goal="Test login authentication flow", tasks=tasks)
            elif "cart" in prompt_lower or "product" in prompt_lower:
                tasks = [
                    PlannerTask(id=1, description="Navigate to product details page", type="navigation", expected_result="Product details visible", dependencies=[], risk_level="low"),
                    PlannerTask(id=2, description="Click add to cart button", type="action", expected_result="Item added to cart", dependencies=[1], risk_level="low"),
                    PlannerTask(id=3, description="Navigate to cart page", type="navigation", expected_result="Cart page loaded", dependencies=[2], risk_level="low"),
                    PlannerTask(id=4, description="Verify cart item count matches addition", type="assertion", expected_result="Item count updated", dependencies=[3], risk_level="medium"),
                ]
                return PlannerPlan(goal="Test product add-to-cart and quantity verification", tasks=tasks)
            elif "checkout" in prompt_lower or "broken" in prompt_lower or "link" in prompt_lower:
                tasks = [
                    PlannerTask(id=1, description="Navigate to cart or homepage", type="navigation", expected_result="Page loaded successfully", dependencies=[], risk_level="low"),
                    PlannerTask(id=2, description="Click navigation / action link", type="action", expected_result="Target route requested", dependencies=[1], risk_level="medium"),
                    PlannerTask(id=3, description="Verify target page status code and content", type="assertion", expected_result="HTTP 200 and valid destination content", dependencies=[2], risk_level="high"),
                ]
                return PlannerPlan(goal="Test navigation routes and verify absence of broken links", tasks=tasks)
            elif "contact" in prompt_lower or "form" in prompt_lower:
                tasks = [
                    PlannerTask(id=1, description="Navigate to contact page", type="navigation", expected_result="Contact form displayed", dependencies=[], risk_level="low"),
                    PlannerTask(id=2, description="Submit empty form to test required validations", type="action", expected_result="Validation error displayed", dependencies=[1], risk_level="low"),
                    PlannerTask(id=3, description="Fill valid form details and submit", type="action", expected_result="Form submission accepted", dependencies=[2], risk_level="medium"),
                ]
                return PlannerPlan(goal="Test form submission and validation edge cases", tasks=tasks)
            else:
                tasks = [
                    PlannerTask(id=1, description="Load target webpage", type="navigation", expected_result="Page DOM loaded", dependencies=[], risk_level="low"),
                    PlannerTask(id=2, description="Examine interactive elements", type="perception", expected_result="Interactive elements identified", dependencies=[1], risk_level="low"),
                    PlannerTask(id=3, description="Perform primary user action", type="action", expected_result="Action succeeds without uncaught exception", dependencies=[2], risk_level="medium"),
                    PlannerTask(id=4, description="Verify page state stability", type="assertion", expected_result="Page remains responsive", dependencies=[3], risk_level="low"),
                ]
                return PlannerPlan(goal="Perform general web exploration and stability test", tasks=tasks)
        if response_model is not None:
            return response_model()
        return {"status": "ok", "message": "Fallback model generated"}

