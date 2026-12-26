"""모델 파일 없이 임베딩 로딩과 문서 배치 크기를 확인한다."""
import sys
import unittest
from array import array
from pathlib import Path
from unittest.mock import Mock, call, patch

from fastembed.common.onnx_model import OnnxModel
from onnxruntime import SessionOptions

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from marong.embed import Embeddings


class EmbeddingsTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.emb = Embeddings("fixture", "cache")
        self.addCleanup(self.emb._pool.shutdown)
        self.session = SessionOptions()
        self.model = Mock()
        self.model.passage_embed.side_effect = lambda texts, **kw: [
            array("f", [i, 1]) for i in range(len(texts))
        ]

        def fake_text_embedding(*, model_name, cache_dir, **options):
            OnnxModel.add_extra_session_options(self.session, options)
            return self.model

        self.create = self.enterContext(patch("fastembed.TextEmbedding", side_effect=fake_text_embedding))

    async def test_session_options_and_restore(self):
        original = vars(OnnxModel)["add_extra_session_options"]
        await self.emb._load()
        self.assertTrue(self.emb.ready, self.emb.error)
        self.assertEqual(self.emb.dim, 2)
        self.create.assert_called_once_with(model_name="fixture", cache_dir="cache", enable_cpu_mem_arena=False)
        self.assertFalse(self.session.enable_cpu_mem_arena)
        self.assertEqual(self.session.get_session_config_entry("session.disable_prepacking"), "1")
        self.assertIs(vars(OnnxModel)["add_extra_session_options"], original)

    async def test_batch_size_for_warmup_and_documents(self):
        await self.emb._load()
        texts = [str(i) for i in range(17)]
        self.assertEqual(await self.emb.documents(texts), [[i, 1] for i in range(17)])
        self.assertEqual(self.model.passage_embed.call_args_list,
                         [call(["준비"], batch_size=8), call(texts, batch_size=8)])

    async def test_missing_or_changed_hook(self):
        class ChangedModel:
            @classmethod
            def add_extra_session_options(cls, options):
                pass

        class KeywordOnlyModel:
            @classmethod
            def add_extra_session_options(cls, *, session_options, extra_options):
                pass

        self.create.side_effect = None
        self.create.return_value = self.model
        for model in (object, ChangedModel, KeywordOnlyModel):
            with self.subTest(model=model), patch("fastembed.common.onnx_model.OnnxModel", model):
                with self.assertLogs("embed", "WARNING"):
                    await self.emb._load()
                self.assertIsNone(self.emb.error)
                self.assertTrue(self.emb.ready)

    async def test_rejected_config_entry_still_loads(self):
        self.session = Mock()
        self.session.add_session_config_entry.side_effect = RuntimeError
        with self.assertLogs("embed", "WARNING"):
            await self.emb._load()
        self.assertTrue(self.emb.ready, self.emb.error)
        self.assertFalse(self.session.enable_cpu_mem_arena)

    async def test_load_error_restores_hook_without_retrying(self):
        original = vars(OnnxModel)["add_extra_session_options"]
        self.create.side_effect = RuntimeError("load failed")
        with self.assertLogs("embed", "ERROR"):
            await self.emb._load()
        self.assertFalse(self.emb.ready)
        self.create.assert_called_once()
        self.assertIs(vars(OnnxModel)["add_extra_session_options"], original)


if __name__ == "__main__":
    unittest.main()
