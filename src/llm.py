import os
import openai
import time
from typing import Dict, Any, List
from dotenv import load_dotenv

load_dotenv()


class LLMClient:
    def __init__(
        self,
        model_name: str,
        provider_url: str,
        rate_limit_sleep: float = 60.0,
        error_sleep: float = 5.0,
    ) -> None:
        self.model_name = model_name
        self.provider_url = provider_url
        self.rate_limit_sleep = rate_limit_sleep
        self.error_sleep = error_sleep
        keys_string = ""
        if "groq" in provider_url.lower():
            keys_string = os.getenv("GROQ_API_KEY", "")
        elif "openrouter" in provider_url.lower():
            keys_string = os.getenv("OPENROUTER_API_KEY", "")
        self.api_keys = [key.strip() for key in keys_string.split(",") if key.strip()]
        if not self.api_keys:
            raise ValueError(f"No API key configured for provider URL: {provider_url}")
        self.key_index = 0
        self.client = openai.OpenAI(
            base_url=self.provider_url,
            api_key=self.api_keys[self.key_index],
            max_retries=0,
        )

    def rotate_key(self) -> None:
        self.key_index = (self.key_index + 1) % len(self.api_keys)
        self.client.api_key = self.api_keys[self.key_index]

    def generate(self, messages: List[Any], max_tokens: int) -> Dict[str, Any]:
        start_time = time.time()
        retries = 0
        max_retries = 3
        while retries <= max_retries:
            try:
                chat_completion = self.client.chat.completions.create(
                    messages=messages,
                    model=self.model_name,
                    max_tokens=max_tokens
                )
                end_time = time.time()
                request_time_ms = (end_time - start_time) * 1000
                content = chat_completion.choices[0].message.content or ""
                input_tokens = (chat_completion.usage.prompt_tokens
                                if chat_completion.usage else 0)
                output_tokens = (chat_completion.usage.completion_tokens
                                 if chat_completion.usage else 0)
                return {
                    "content": content,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "request_time_ms": request_time_ms,
                    "retries": retries,
                    "error": None
                }
            except openai.RateLimitError:
                retries += 1
                if retries <= max_retries:
                    self.rotate_key()
                    time.sleep(self.rate_limit_sleep)
            except Exception as e:
                retries += 1
                print(e)
                if retries <= max_retries:
                    time.sleep(self.error_sleep)
        return {
            "content": "",
            "input_tokens": 0,
            "output_tokens": 0,
            "request_time_ms": (time.time() - start_time) * 1000,
            "retries": max_retries,
            "error": "Max retries"
        }
