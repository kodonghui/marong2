"""문장 임베딩(서버 CPU에서 계산). 대화 원문을 다른 회사 API 로 보내지 않는다.
fastembed(ONNX)가 처음 쓸 때 모델을 한 번 내려받아 EMBED_CACHE_DIR 에 둔다(embeddinggemma 약 1.2GB).
모델은 뒤에서 불러오고, 준비되기 전에는 None 을 돌려준다. 그동안 답장은 '비슷한 예전 대화' 없이 나간다."""
import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from inspect import signature
from threading import Lock

log = logging.getLogger("embed")
_LOAD_LOCK = Lock()
_BATCH_SIZE = 8

# 모델 카드가 권하는 검색용 접두어: (질문에 붙일 것, 저장할 문장에 붙일 것)
PREFIXES = {
    "google/embeddinggemma-300m": ("task: search result | query: ", "title: none | text: "),
    "intfloat/multilingual-e5-large": ("query: ", "passage: "),
}


@contextmanager
def _without_prepacking():
    """fastembed가 인자로 노출하지 않는 설정을 모델 생성 중에만 추가한다."""
    try:
        from fastembed.common.onnx_model import OnnxModel

        original = vars(OnnxModel)["add_extra_session_options"]
        params = signature(OnnxModel.add_extra_session_options).parameters
        if (not isinstance(original, classmethod) or tuple(params) != ("session_options", "extra_options")
                or any(p.kind != p.POSITIONAL_OR_KEYWORD for p in params.values())):
            raise TypeError("unexpected add_extra_session_options signature")

        @classmethod
        def add_options(cls, session_options, extra_options):
            original.__func__(cls, session_options, extra_options)
            try:
                session_options.add_session_config_entry("session.disable_prepacking", "1")
            except Exception as exc:
                log.warning("ONNX 사전 패킹을 끄지 못함 (%s)", type(exc).__name__)

        OnnxModel.add_extra_session_options = add_options
    except Exception as exc:
        log.warning("fastembed 세션 설정 함수를 감쌀 수 없음 (%s)", type(exc).__name__)
        yield
        return
    try:
        yield
    finally:
        OnnxModel.add_extra_session_options = original


class Embeddings:
    def __init__(self, model: str, cache_dir: str):
        self.model = model
        self.cache_dir = cache_dir
        self.dim: int | None = None
        self.error: str | None = None
        self._m = None
        self._loading: asyncio.Task | None = None
        # ONNX 계산은 한 줄로 세워 한 번에 하나씩(이벤트 루프는 막지 않음)
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="embed")
        self._q, self._d = PREFIXES.get(model, ("", ""))

    @property
    def enabled(self) -> bool:
        return bool(self.model)

    @property
    def ready(self) -> bool:
        return self._m is not None

    def start(self) -> None:
        if self.enabled and self._loading is None:
            self._loading = asyncio.create_task(self._load())

    async def wait_ready(self, timeout: float) -> bool:
        self.start()
        if self._loading is not None:
            try:
                await asyncio.wait_for(asyncio.shield(self._loading), timeout)
            except asyncio.TimeoutError:
                pass
        return self.ready

    async def _load(self) -> None:
        def load():
            from fastembed import TextEmbedding  # 무거운 import 는 쓸 때만
            # 여러 인스턴스가 동시에 같은 클래스 메서드를 교체하지 않도록 한다.
            with _LOAD_LOCK, _without_prepacking():
                m = TextEmbedding(model_name=self.model, cache_dir=self.cache_dir, enable_cpu_mem_arena=False)
            dim = len(next(iter(m.passage_embed([self._d + "준비"], batch_size=_BATCH_SIZE))))
            return m, dim
        try:
            self._m, self.dim = await asyncio.get_running_loop().run_in_executor(self._pool, load)
            log.info("임베딩 모델 준비됨 model=%s dim=%d", self.model, self.dim)
        except Exception as e:
            self.error = f"{type(e).__name__}: {str(e)[:200]}"
            log.error("임베딩 모델을 불러오지 못함(기억 검색 없이 답함) %s", self.error)

    async def query(self, text: str) -> list[float] | None:
        if not self.ready:
            return None
        m, prefix = self._m, self._q
        out = await asyncio.get_running_loop().run_in_executor(
            self._pool, lambda: next(iter(m.query_embed([prefix + text]))))
        return out.tolist()

    async def documents(self, texts: list[str]) -> list[list[float]] | None:
        if not self.ready:
            return None
        m, prefix = self._m, self._d
        out = await asyncio.get_running_loop().run_in_executor(
            self._pool, lambda: list(m.passage_embed([prefix + t for t in texts], batch_size=_BATCH_SIZE)))
        return [v.tolist() for v in out]
