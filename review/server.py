"""HTTP API локальной проверки и выдача собранного интерфейса."""

import json
import re
import sqlcipher3 as sqlite3
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from threading import Lock
from time import perf_counter
from uuid import uuid4

from flask import Flask, Request, abort, current_app, g, jsonify, request, send_file, send_from_directory
from werkzeug.exceptions import HTTPException

from . import accounts, documents, llm, disputa, legal, classification
from .engine import analyze
from .retrieval import evidence
from .run_modes import COURSE_COOKIE, open_store
from .database import StorageError
from .isolated_import import read_with_info
from .validation import _inputs, _object, _text
from . import workspace, scope, drafts, policies, redaction, retention, auto_backup, approval, comments, notifications

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "frontend" / "dist"
RESULTS = ROOT / "evaluation" / "results.json"
EVALUATIONS = {
    "golden": "results.json", "challenge": "challenge-results.json",
    "holdout": "holdout-results.json", "blind-v2": "v2/blind-v2-results.json",
    "fresh-v21": "v21/fresh-v21-results.json", "final-v22": "v22/final-v22-results.json",
    "independent-v23": "v23/independent-v23-results.json",
    "current": "defense/combined-z.json",
    "study": "defense/metrics.json",
    "archive-x": "stage9/current-results.json",
}
PDF_LOCK = Lock()
DISPUTA_LOCK = Lock()
CONFLICT = "Отчёт уже изменён в другой вкладке. Откройте свежую версию в истории."
HTTP_ERRORS = {
    400: "Проверьте параметры запроса.",
    401: "Для продолжения войдите в аккаунт.",
    403: "Доступ возможен только из локального приложения.",
    404: "Запрошенная страница или проверка не найдена.",
    405: "Для этого действия нужен другой метод запроса.",
    413: "Размер запроса слишком велик. Загрузите один файл до 50 МБ.",
    415: "Для запроса нужен формат JSON.",
    500: "Не удалось выполнить операцию. Повторите попытку.",
}


def _course_enabled() -> bool:
    return (current_app.config["ALLOW_COURSE"] and g.get("user", {}).get("role") == "admin"
            and disputa.available())


def _new_report(body: dict) -> dict:
    data = _inputs(body["inputs"])
    mode = body["mode"]
    if mode not in ("llm", "rules", "disputa", "auto"):
        abort(400, "Выберите режим проверки.")
    started = perf_counter()
    hints = {}
    warning = ""
    remote = {}
    if mode == "auto":
        from . import automatic
        findings, hints, mode, warning, remote = automatic.check(data)
    elif warning := scope.warning_for(data):
        mode = "rules"
    elif mode == "disputa":
        if body.get("consent") is not True:
            abort(400, "Подтвердите отправку договора в Disputa и расход лимита команды.")
        if body.get("model") not in disputa.MODELS:
            abort(400, "Выберите модель из списка Disputa.")
        if not _course_enabled():
            abort(400, "Disputa недоступна. Выберите локальную проверку.")
        if not DISPUTA_LOCK.acquire(blocking=False):
            abort(429, "Запрос к Disputa уже выполняется. Дождитесь его завершения.")
        try:
            remote["requested_model"] = body["model"]
            hints, remote["usage"] = disputa.extract({k: v for k, v in data.items() if k != "options"}, body["model"])
        except RuntimeError as error:
            mode = "fallback"
            reason = error.user_message if isinstance(error, disputa.ProviderError) else str(error)
            warning = f"{reason} Договор проверен по правилам без ИИ."
        finally:
            DISPUTA_LOCK.release()
    elif mode == "llm":
        try:
            hints = llm.extract(data)
            remote["local_model"] = llm.diagnostics()
            if remote["local_model"].get("reserve"):
                warning = "Основная модель недоступна. Проверка выполнена с помощью резервной локальной модели."
        except RuntimeError:
            mode = "fallback"
            warning = "Проверка с ИИ недоступна. Договор проверен по правилам."
    if body["mode"] != "auto":
        findings = analyze(data, hints)
    coverage = scope.supplement(data, findings)
    if data.get("options", {}).get("legal"):
        issues, remote["law"] = legal.inspect(data)
        findings.extend(issues)
        findings.sort(key=classification.priority)
        coverage.extend(dict(code=f["code"], title=f["title"], location=f["location"],
                             scope="legal", quote=f["quote"]) for f in issues)
    for finding in findings:
        finding.update(status="pending", note="", edited_suggestion="")
    return {
        "id": str(uuid4()), "title": data["title"], "revision": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "inputs": data, "mode": mode, "warning": warning, "hints": hints, **remote,
        "duration_ms": round((perf_counter() - started) * 1000, 2),
        "decision": "pending", "comment": "", "findings": findings,
        "retrieval": evidence(data, per_source=1), "coverage": coverage,
    }


def _apply_decisions(report: dict, body: dict) -> None:
    revision = body["revision"]
    if type(revision) is not int or revision != report["revision"]:
        abort(409, CONFLICT)
    decision = body["decision"]
    if not isinstance(decision, str) or decision not in documents.DECISIONS:
        abort(400, "Неизвестное решение по договору.")
    comment = _text(body["comment"], "Комментарий", 4000, required=False)
    changes = body["findings"]
    if not isinstance(changes, list) or len(changes) != len(report["findings"]):
        abort(400, "Список замечаний должен совпадать с исходным отчётом.")
    originals = {item["code"]: item for item in report["findings"]}
    reopening = report["decision"] != "pending"
    if reopening and (decision != "pending" or comment != report["comment"]):
        abort(409, "Сначала верните договор на рассмотрение.")
    for change in changes:
        from . import insights
        insights.validate_change(change)
        code = change["code"]
        if not isinstance(code, str) or code not in originals:
            abort(400, "Замечание отсутствует в отчёте или указано дважды.")
        original = originals.pop(code)
        status = change["status"]
        if not isinstance(status, str) or status not in documents.STATUSES:
            abort(400, "Неизвестный статус замечания.")
        if decision != "pending" and status == "pending":
            abort(400, "Перед решением по договору рассмотрите все замечания.")
        note = _text(change["note"], "Комментарий к замечанию", 4000, required=False)
        if status == "dismissed" and not note:
            abort(400, "Укажите причину отклонения замечания.")
        edit = _text(change["edited_suggestion"], "Редакция сотрудника", 4000, required=False)
        if reopening and any(change[key] != original.get(key) for key in change):
            abort(409, "Сначала верните договор на рассмотрение.")
        insights.apply_feedback(original, change)
        original.update(status=status, note=note, edited_suggestion=edit)
    report.update(decision=decision, comment=comment, revision=revision + 1)


class LocalRequest(Request):
    # Размер всего тела ограничен и в Waitress, и во Flask. Не переносим
    # содержимое multipart в стандартный временный файл Werkzeug.
    def _get_file_stream(self, total_content_length, content_type, filename=None, content_length=None):
        return BytesIO()


def create_app(db_path=None, *, allow_course=False, closed_registration=False) -> Flask:
    app = Flask(__name__, static_folder=None)
    app.request_class = LocalRequest
    app.config["CLOSED_REGISTRATION"] = closed_registration
    app.config["ALLOW_COURSE"] = allow_course
    if allow_course:
        app.config["SVERKA_SESSION_COOKIE"] = COURSE_COOKIE
    app.json.ensure_ascii = False
    app.config.update(MAX_CONTENT_LENGTH=documents.MAX_BYTES + 128 * 1024, MAX_FORM_PARTS=4)
    store = open_store(db_path, course=allow_course)
    app.extensions["reports"] = store

    @app.before_request
    def local_only():
        if request.remote_addr not in ("127.0.0.1", "::1"):
            abort(403)
        if not re.fullmatch(r"(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?", request.host, re.I):
            abort(403)
        if request.path.startswith("/api/") or request.method not in ("GET", "HEAD", "OPTIONS"):
            origin = request.headers.get("Origin")
            if origin is not None and origin != request.host_url.rstrip("/"):
                abort(403)
            if request.headers.get("Sec-Fetch-Site") not in (None, "same-origin", "none"):
                abort(403)
            if request.headers.get("Sec-Fetch-Mode") == "navigate" and request.path != "/api/status":
                abort(403)
            if request.path != "/api/import" and not re.fullmatch(r"/api/reports/[\w-]+/preview/\d+", request.path):
                if request.path.startswith(("/api/auth/", "/api/account/", "/api/users/")):
                    request.max_content_length = 16_384
                elif (request.path in ("/api/reports", "/api/intake-check", "/api/privacy/redact", "/api/draft")
                      or request.path.startswith(("/api/drafts", "/api/library"))):
                    request.max_content_length = 10_000_000
                else:
                    request.max_content_length = 1_200_000

    accounts.install(app, store.path)
    workspace.install(app, store)
    drafts.install(app, store)
    policies.install(app, store)
    redaction.install(app)
    retention.install(app, store)
    auto_backup.install(app, store.path)
    approval.install(app, store)
    comments.install(app, store)
    notifications.install(app, store)
    from . import knowledge, insights, updates, intake_check
    intake_check.install(app, store)
    knowledge.install(app, store)
    insights.install(app, store)
    updates.install(app)
    legal.install(app, store.path)

    @app.before_request
    def same_account():
        requested = request.headers.get("X-Sverka-User")
        if requested and getattr(g, "user", None) and requested != g.user["id"]:
            abort(401, "Учётная запись изменилась в другой вкладке.")

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
        response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=(), payment=(), usb=()"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "font-src 'self' data:; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; "
            "form-action 'self'; connect-src 'self'; frame-src 'none'; worker-src 'none'"
        )
        if not request.path.startswith("/assets/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(HTTPException)
    def http_error(exc):
        message = HTTP_ERRORS.get(exc.code, "Не удалось выполнить запрос.")
        if exc.description != type(exc).description:
            message = exc.description
        return jsonify(error=message), exc.code

    @app.errorhandler(StorageError)
    @app.errorhandler(sqlite3.Error)
    def storage_error(exc):
        app.logger.error("Ошибка хранилища %s", type(exc).__name__)
        return jsonify(error="Хранилище временно недоступно. Повторите попытку."), 503

    @app.get("/")
    def index():
        if not (DIST / "index.html").is_file():
            abort(503, "Сервис временно недоступен. Обратитесь к администратору.")
        return send_from_directory(DIST, "index.html", conditional=False)

    @app.get("/assets/<path:filename>")
    def assets(filename):
        return send_from_directory(DIST / "assets", filename)

    @app.get("/api/status")
    def status():
        response = jsonify(model=llm.available())
        response.headers["X-Sverka"] = "1"
        return response

    @app.get("/api/disputa")
    def course_models():
        if _course_enabled():
            return jsonify(configured=True, models=disputa.MODELS, examples=disputa.approved_examples())
        return jsonify(configured=False, models=disputa.MODELS)

    @app.get("/api/examples")
    def examples():
        samples = disputa.approved_examples()
        if len(samples) != len(disputa.ALLOWED_EXAMPLES):
            abort(503, "Не удалось проверить целостность примеров. Восстановите исходные файлы.")
        return jsonify(samples)

    @app.get("/api/evaluation")
    def evaluation():
        dataset = request.args.get("set", "golden")
        if dataset not in EVALUATIONS:
            abort(400, "Неизвестный набор примеров.")
        path = RESULTS if dataset == 'golden' else RESULTS.parent / EVALUATIONS[dataset]
        if not path.exists():
            return jsonify(methods=[])
        return send_file(path, mimetype="application/json", conditional=False)

    @app.get("/api/evaluation/models")
    def model_trials():
        trials = []
        for path in sorted((RESULTS.parent / "v2" / "models").glob("*-6t-16.json")):
            item = json.loads(path.read_text(encoding="utf-8"))
            result = item["summary"]
            trials.append(dict(name=item["model_id"], correct=item["correct"], total=item["total"],
                               complete=item["complete"], count=result["count"], failures=result["failures"],
                               peak_kib=item["peak_kib"], mean_ms=result["mean_ms"], p95_ms=result["p95_ms"],
                               f1=result["f1"]))
        return jsonify(trials)

    @app.get("/api/evaluation/rechecks")
    def rechecks():
        # Читаем только зафиксированные итоги. Ни запуск модели, ни доступ к базе
        # сотрудников для расчёта показателей не нужны.
        rows = []
        for name in ("blind-v2", "fresh-v21", "final-v22", "independent-v23"):
            reference = RESULTS.parent / EVALUATIONS[name]
            current = RESULTS.parent / "v231" / (name + "-results.json")
            if not current.exists() or not reference.exists():
                continue
            gold = json.loads((RESULTS.parent / (name + ".json")).read_bytes())
            labels = {c["id"]: {code: entry["kind"] for code, entry in c["expected"].items()}
                      for c in gold}
            first = json.loads(reference.read_bytes())
            last = json.loads(current.read_bytes())
            if first["dataset_sha256"] != last["dataset_sha256"]:
                continue
            def hybrid(report):
                return next(m for m in report["methods"] if m["id"] == "hybrid")
            original, replay = hybrid(first), hybrid(last)
            kinds = 0
            for case in replay["cases"]:
                found = {code: "clarify" if code in case["clarifications"] else "deviation"
                         for code in case["predicted"]}
                kinds += found == labels[case["id"]]
            rows.append(dict(name=name, count=len(labels), first=original["test"]["f1"],
                             latest=replay["test"]["f1"], typed=kinds,
                             exact=sum(item["predicted"] == item["expected"] for item in replay["cases"])))
        return jsonify(rows)

    @app.get("/api/evaluation/examples")
    def evaluation_examples():
        examples = []
        for name, run in EVALUATIONS.items():
            path = ROOT / "evaluation" / f"{name}.json"
            if not path.exists() or not (RESULTS.parent / run).exists():
                continue
            for case in json.loads(path.read_text(encoding="utf-8")):
                split = case["split"] if name == "golden" else name
                examples.append(dict(id=case["id"], title=case["title"], split=split, data=case["data"]))
        return jsonify(examples)

    @app.post("/api/import")
    def import_file():
        files = request.files.getlist("file")
        if len(files) != 1 or len(request.files) != 1 or not files[0].filename:
            abort(400, "Выберите один файл.")
        uploaded = files[0]
        raw = uploaded.read(documents.MAX_BYTES + 1)
        if len(raw) > documents.MAX_BYTES:
            abort(413)
        try:
            text, pages = read_with_info(uploaded.filename, raw)
            return jsonify(text=text, ocr_pages=pages) if pages else jsonify(text=text)
        except ValueError as error:
            abort(400, str(error))

    @app.get("/api/reports")
    def history():
        return jsonify(store.summaries(g.user["id"]))

    @app.post("/api/reports")
    def create_report():
        payload = request.get_json()
        fields = {"inputs", "mode"}
        if isinstance(payload, dict) and payload.get("mode") == "disputa":
            if not _course_enabled():
                abort(400, "Внешняя проверка недоступна. Выберите локальный режим.")
            # Сверяем до нормализации полей, иначе, например, strip() может
            # скрыть изменения исходного текста. Адаптер проверит ещё раз.
            if not disputa.approved_name(payload.get("inputs")):
                abort(400, disputa.EXAMPLES_ONLY)
            fields.update({"model", "consent"})
        if isinstance(payload, dict):
            fields.update({"parent_id", "draft_revision", "draft_id"}.intersection(payload))
            if payload.get("mode") != "disputa" and "counterparty" in payload:
                fields.add("counterparty")
        _object(payload, fields)
        key = knowledge.counterparty(payload.get("counterparty", ""))
        parent_id = payload.get("parent_id")
        draft_revision = payload.get("draft_revision")
        draft_id = payload.get("draft_id")
        if "draft_id" in payload and (draft_revision is None or not isinstance(draft_id,str) or not draft_id):
            abort(400, "Проверьте черновик и номер редакции.")
        actor = g.user["id"]
        # До запуска модели отклоняем недоступную версию и устаревший черновик.
        store.preflight(actor, parent_id, draft_revision, draft_id)
        report = _new_report(payload)
        policies.apply(store,actor,report)
        store.insert(report, actor, parent_id=parent_id, draft_revision=draft_revision, draft_id=draft_id,
                     counterparty=key)
        return jsonify(find_report(report["id"])), 201

    def find_report(report_id):
        report = store.get(report_id, g.user["id"])
        if report is None:
            abort(404, "Проверка не найдена. Откройте историю и выберите другой договор.")
        return report

    from . import preview, assistant
    assistant.install(app, find_report)
    preview.install(app, find_report)

    @app.get("/api/reports/<report_id>")
    def get_report(report_id):
        return jsonify(find_report(report_id))

    @app.patch("/api/reports/<report_id>")
    def save_decisions(report_id):
        report = find_report(report_id)
        if report["next_id"]:
            abort(409, "Эта версия доступна только для чтения. Откройте следующую версию.")
        if report["assignee_id"] and (
            report["assignee_id"] != g.user["id"] or report["decision"] != "pending"
        ):
            abort(403, "Доступно только чтение. Владелец может отозвать назначение.")
        body = _object(request.get_json(), {"revision", "findings", "decision", "comment"})
        route = report.get("approval")
        if route and route["status"] in {"approved", "returned"}:
            abort(409, "Решение по завершённому маршруту сохранено. Для новой проверки откройте новую версию.")
        if route and route["status"] == "active" and body["decision"] != "pending":
            abort(409, "Примите решение кнопкой текущего этапа согласования.")
        previous = report["decision"]
        _apply_decisions(report, body)
        action = "Изменены замечания к договору"
        if previous != report["decision"]:
            insights.mark_decision(report)
            action = "Решение по договору — " + documents.DECISIONS[report["decision"]]
        if not store.update(report, g.user["id"], action):
            abort(409, CONFLICT)
        return jsonify(report)

    @app.post("/api/reports/<report_id>/assign")
    def assign_report(report_id):
        payload = _object(request.get_json(), {"revision", "assignee_id"})
        return jsonify(store.assign(report_id, g.user["id"], payload["revision"], payload["assignee_id"]))

    @app.get("/api/reports/<report_id>/export/<fmt>")
    def export(report_id, fmt):
        report = find_report(report_id)
        protocol = fmt in {"protocol-pdf", "protocol-docx"}
        extension = fmt.removeprefix("protocol-") if protocol else fmt
        if fmt == "changes-docx":
            from .amendments import tracked_docx
            if not any(row["status"]=="accepted" for row in report["findings"]):
                abort(400, "Сначала примите хотя бы одну правку.")
            raw = tracked_docx(report)
            extension = "docx"
        elif fmt == "json":
            raw = json.dumps(report, ensure_ascii=False, indent=2).encode("utf-8")
        elif extension == "docx":
            raw = documents.make_docx(report, protocol=protocol)
        elif extension == "pdf":
            # ReportLab использует общий реестр шрифтов во время сборки PDF.
            with PDF_LOCK:
                try:
                    raw = documents.make_pdf(report, protocol=protocol)
                except RuntimeError:
                    abort(503, "Не удалось создать PDF. Скачайте отчёт в формате Word.")
        else:
            abort(404, "Доступны выгрузки в PDF, DOCX и JSON.")
        store.log_export(g.user["id"], report_id, fmt)
        return send_file(
            BytesIO(raw), as_attachment=True, download_name=f"sverka-{'protocol-' if protocol else ''}{report_id[:8]}.{extension}"
        )

    return app
