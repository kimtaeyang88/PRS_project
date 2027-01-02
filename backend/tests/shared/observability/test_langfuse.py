import os
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from langchain_core.callbacks import BaseCallbackHandler

from shared.observability.langfuse import (
    create_callback_handler,
    create_langfuse_client,
    langfuse_client_from_env,
    trace_id_of,
)

KEYS = ("LANGFUSE_BASE_URL", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY")


class ClientTest(TestCase):
    def setUp(self):
        patcher = patch.dict(os.environ)
        patcher.start()
        self.addCleanup(patcher.stop)
        for key in KEYS:
            os.environ.pop(key, None)

    def test_키가_없으면_None이다(self):
        self.assertIsNone(langfuse_client_from_env())
        os.environ["LANGFUSE_PUBLIC_KEY"] = f"pk-lf-{uuid4()}"
        self.assertIsNone(langfuse_client_from_env())  # 비밀 키 없음
        os.environ.pop("LANGFUSE_PUBLIC_KEY")
        os.environ["LANGFUSE_SECRET_KEY"] = str(uuid4())
        self.assertIsNone(langfuse_client_from_env())  # 공개 키 없음

    def test_키가_있어도_HTTPS_주소가_아니면_거부한다(self):
        os.environ.update(
            LANGFUSE_PUBLIC_KEY=f"pk-lf-{uuid4()}", LANGFUSE_SECRET_KEY=str(uuid4())
        )
        for url in ("", "http://langfuse.invalid", "https://user@langfuse.invalid"):
            with self.subTest(url=url):
                os.environ["LANGFUSE_BASE_URL"] = url
                with self.assertRaises(ValueError) as caught:
                    langfuse_client_from_env()
                # 오류 메시지에 키가 담기지 않는다.
                self.assertNotIn(
                    os.environ["LANGFUSE_SECRET_KEY"], str(caught.exception)
                )

    def test_주소와_두_키가_있으면_가림_함수를_넣어_클라이언트를_만든다(self):
        os.environ.update(
            LANGFUSE_BASE_URL="https://langfuse.invalid",
            LANGFUSE_PUBLIC_KEY=f"pk-lf-{uuid4()}",
            LANGFUSE_SECRET_KEY=str(uuid4()),
        )

        def mask(*, data, **_):
            return "가림"

        client = langfuse_client_from_env(mask=mask)
        self.addCleanup(client.shutdown)
        self.assertIsNotNone(client)
        self.assertIs(client._mask, mask)

    def test_직접_만들_때도_주소와_키를_확인한다(self):
        with self.assertRaises(ValueError):
            create_langfuse_client(
                base_url="https://langfuse.invalid", public_key="", secret_key="x"
            )


class TraceIdTest(TestCase):
    def test_이미_trace_ID_형식이면_그대로_쓴다(self):
        run_id = uuid4().hex
        self.assertEqual(trace_id_of(run_id), run_id)

    def test_그_밖의_run_id는_늘_같은_trace_ID가_된다(self):
        first = trace_id_of("run-1")
        self.assertRegex(first, r"[0-9a-f]{32}")
        self.assertEqual(first, trace_id_of("run-1"))
        self.assertNotEqual(first, trace_id_of("run-2"))

    def test_콜백의_trace_ID는_run_id에서_온다(self):
        handler = create_callback_handler("run-1")
        self.assertIsInstance(handler, BaseCallbackHandler)
        self.assertEqual(handler._trace_context, {"trace_id": trace_id_of("run-1")})
