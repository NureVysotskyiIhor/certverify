"""REST API: віддає інтерфейсу те, чого немає в ланцюгу, і приймає скани. Документація OpenAPI – /docs."""
import time
from collections import defaultdict, deque
from typing import Annotated

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request as HttpRequest, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from psycopg import OperationalError
from psycopg_pool import PoolTimeout
from pydantic import BaseModel
from requests.exceptions import RequestException

from . import auth
from .chain import Chain, State
from .config import Settings
from .detector import check_image
from .storage import IntegrityError, Storage

UPLOADS_PER_MINUTE = 10
MAX_ID = 2 ** 63 - 1


class Uploaded(BaseModel):
    request_id: int
    sha256: str
    bytes: int
    matches_certificate: bool


class JobStatus(BaseModel):
    request_id: int
    state: str
    job: str | None
    attempts: int
    error: str | None
    verdict_tx: str | None


class Health(BaseModel):
    database: bool
    blockchain: bool
    latest_block: int | None
    oracle_block: int | None
    pending_jobs: int | None


RequestId = Annotated[int, Path(ge=1, le=MAX_ID, description="Номер запиту в контракті")]


def create_app(settings: Settings, chain: Chain, storage: Storage, model_card: dict) -> FastAPI:
    app = FastAPI(title="CertVerify API", version="1.0.0", description="Скани, звіти моделі та стан оракула")
    app.add_middleware(CORSMiddleware, allow_origins=[settings.allowed_origin], allow_methods=["GET", "POST"],
                       allow_headers=["X-Timestamp", "X-Signature", "Content-Type"])
    uploads: dict[str, deque] = defaultdict(deque)

    def unavailable(what: str):
        """Збій вузла чи бази – не помилка користувача: пояснюємо, що сталося, і радимо повторити."""
        def answer(_: HttpRequest, __: Exception) -> JSONResponse:
            return JSONResponse({"detail": f"{what} тимчасово недоступна. Спробуйте за хвилину: записи в ланцюгу не втрачено"}, 503, {"Retry-After": "30"})
        return answer

    for kind in (RequestException, ConnectionError):
        app.add_exception_handler(kind, unavailable("Мережа Ethereum"))
    for kind in (OperationalError, PoolTimeout):
        app.add_exception_handler(kind, unavailable("База даних"))

    def find(request_id: int):
        request = chain.request(request_id)
        if request is None:
            raise HTTPException(404, "Такого запиту немає в контракті")
        return request

    def allow(action: str, roles: tuple):
        """Перевіряє підпис і те, що адреса є стороною саме цього запиту."""
        def check(request_id: RequestId, x_timestamp: Annotated[int, Header()], x_signature: Annotated[str, Header()]):
            address = auth.signer(action, request_id, x_timestamp, x_signature, settings.chain_id, settings.journal)
            request = find(request_id)
            if address not in [getattr(request, role) for role in roles]:
                raise HTTPException(403, "Ця адреса не має доступу до запиту")
            return request
        return check

    def limit(address: str) -> None:
        recent, now = uploads[address], time.monotonic()
        while recent and now - recent[0] > 60:
            recent.popleft()
        if len(recent) >= UPLOADS_PER_MINUTE:
            raise HTTPException(429, "Забагато завантажень. Спробуйте за хвилину")
        recent.append(now)

    @app.post("/requests/{request_id}/scan", response_model=Uploaded, summary="Завантажити скан перед submitScan")
    def upload(request_id: RequestId, file: UploadFile, http: HttpRequest,
               request=Depends(allow("завантажити скан", ("employer",)))):
        if request.state != State.CONSENTED:
            raise HTTPException(409, "Скан можна завантажити лише після згоди власника і до подання хешу")
        if int(http.headers.get("content-length", 0)) > settings.max_upload + 10_000:
            raise HTTPException(413, "Файл завеликий")
        limit(request.employer)
        content = file.file.read(settings.max_upload + 1)
        if len(content) > settings.max_upload:
            raise HTTPException(413, "Файл завеликий")
        try:
            check_image(content)
        except ValueError as error:
            raise HTTPException(415, str(error)) from error
        digest = storage.put_scan(request_id, content)
        storage.log("api", "скан завантажено", request_id, digest)
        issued = chain.certificate_hash(request.token_id)
        return Uploaded(request_id=request_id, sha256=digest, bytes=len(content), matches_certificate=digest == issued)

    @app.get("/requests/{request_id}/scan", summary="Поданий скан", response_class=Response)
    def scan(request_id: RequestId, request=Depends(allow("переглянути", ("employer", "holder")))):
        try:
            content = storage.get_scan(request_id, request.scan_hash)
        except IntegrityError as error:
            raise HTTPException(409, str(error)) from error
        return Response(content, media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})

    @app.get("/requests/{request_id}/report", summary="Повний звіт моделі", response_class=Response)
    def report(request_id: RequestId, request=Depends(allow("переглянути", ("employer", "holder")))):
        content = storage.get_report(request_id)
        if content is None or request.state not in (State.CLEAN, State.SUSPICIOUS):
            raise HTTPException(404, "Звіту ще немає")
        return Response(content, media_type="application/json", headers={"Cache-Control": "private, no-store"})

    @app.get("/requests/{request_id}/status", response_model=JobStatus, summary="Стан обробки оракулом")
    def status(request_id: RequestId):
        request, job = find(request_id), storage.job(request_id)
        return JobStatus(request_id=request_id, state=request.state.name, job=job and job["status"], attempts=job["attempts"] if job else 0,
                         error=job and job["error"], verdict_tx=job and job["verdict_tx"])

    @app.get("/model", summary="Картка моделі та її метрики")
    def model() -> dict:
        return model_card

    @app.get("/health", response_model=Health, summary="Стан сервера")
    def health(response: Response):
        block = pending = cursor = None
        try:
            pending, database = len(storage.run("SELECT 1 FROM oracle_jobs WHERE status = 'pending'")), True
            cursor = storage.cursor(settings.journal)
        except Exception:
            database = False
        try:
            block = chain.latest_block()
        except Exception:
            pass
        if not database or block is None:
            response.status_code = 503
        return Health(database=database, blockchain=block is not None, latest_block=block, oracle_block=cursor, pending_jobs=pending)

    return app
