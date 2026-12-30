from unittest.mock import patch
from streamlit.testing.v1 import AppTest
import os
from model_config import provider


def test_settings():
    fake = "mock-credential-not-real"
    with patch.dict(os.environ, {}, clear=True):
        for secrets in [
            {},
            {"DEEPSEEK_API_KEY": fake},
            {"deepseek": {"api_key": fake}},
            {
                "OPENAI_API_KEY": fake,
                "OPENAI_BASE_URL": "https://api.deepseek.com",
                "OPENAI_MODEL": "deepseek-chat",
            },
        ]:
            a = AppTest.from_file("app.py", default_timeout=20)
            a.secrets.update(secrets)
            a.run()
            assert not a.exception
            box = a.checkbox(key="model_consent")
            assert box.disabled == bool(not secrets)
            if secrets:
                assert any("DeepSeek" in x.value for x in a.caption)
                box.check().run()
                next(b for b in a.button if b.label == "生成研究计划").click().run()
                assert a.session_state["draft"]["ai"]
                assert fake not in str(a.session_state["draft"])
                a.checkbox(key="model_consent").uncheck().run()
                assert not a.session_state["draft"]["ai"]
    print("PASS settings")


if __name__ == "__main__":
    test_settings()
