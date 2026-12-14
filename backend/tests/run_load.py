"""Heavy-use test. Not part of pytest; run it by hand from backend/:

    PYTHONPATH=. uv run python tests/run_load.py               # about 20 minutes
    PYTHONPATH=. uv run python tests/run_load.py --pages 50    # a quick version

Builds and starts a separate copy of the stack (project rag-lab-load, its own ports and
data), then removes it. Clerk is real: one temporary user is created and deleted. Gemini is
fake_gemini.py, enforcing the free tier's limit of 30,000 embedding tokens a minute.
"""

import argparse
import io
import os
import re
import subprocess
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import httpx2
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate

from app.auth.clerk import HEADERS
from app.config import REPO_ROOT, get_clerk_settings

PROJECT = "rag-lab-load"
COMPOSE = [
    "docker", "compose", "--project-name", PROJECT,
    "-f", "docker-compose.yml", "-f", "backend/tests/run_load.compose.yml",
]  # fmt: skip
API = "http://localhost:18200"
GEMINI = "http://localhost:18290"
DOCS = "/tenants/default/documents"

failures: list[str] = []


def check(condition: bool, message: str) -> None:
    print(f"  {'ok  ' if condition else 'FAIL'} {message}", flush=True)
    if not condition:
        failures.append(message)


def compose(*args: str, quiet: bool = True) -> str:
    result = subprocess.run(
        [*COMPOSE, *args], cwd=REPO_ROOT, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL if quiet else None,
    )  # fmt: skip
    if result.returncode:
        raise SystemExit(f"docker compose {' '.join(args)} failed")
    return result.stdout


class User:
    """A temporary Clerk user. Tokens last a minute, so they are renewed as needed."""

    def __init__(self) -> None:
        key = get_clerk_settings().clerk_secret_key.get_secret_value()
        if not key.startswith("sk_test_"):
            raise SystemExit("needs the key of a Clerk development instance")
        headers = HEADERS | {"Authorization": f"Bearer {key}"}
        self._clerk = httpx2.Client(
            base_url="https://api.clerk.com/v1", headers=headers, timeout=20
        )
        self.email = f"raglab-e2e-load-{uuid4().hex[:8]}+clerk_test@example.com"
        self.id = self._post("/users", email_address=[self.email], password=f"{uuid4()}-Aa1")["id"]
        self._lock = threading.Lock()
        self._token, self._renew_at = "", 0.0

    def _post(self, path: str, **body: object) -> dict:
        response = self._clerk.post(path, json=body)
        response.raise_for_status()
        return response.json()

    def sign_in(self) -> None:
        self._session = self._post("/sessions", user_id=self.id)["id"]

    def token(self) -> str:
        with self._lock:
            if time.monotonic() >= self._renew_at:
                self._token = self._post(f"/sessions/{self._session}/tokens")["jwt"]
                self._renew_at = time.monotonic() + 40
            return self._token

    def delete(self) -> None:
        self._clerk.delete(f"/users/{self.id}").raise_for_status()


class Client:
    def __init__(self, user: User) -> None:
        self._user = user
        limits = httpx2.Limits(max_connections=100)
        self._http = httpx2.Client(base_url=API, timeout=120, limits=limits)

    def call(self, method: str, path: str, **kwargs: object) -> httpx2.Response:
        headers = {"Authorization": f"Bearer {self._user.token()}"}
        return self._http.request(method, path, headers=headers, **kwargs)

    def upload(self, name: str, data: bytes) -> httpx2.Response:
        return self.call("POST", DOCS, files={"file": (name, data)})

    def ask(self, question: str) -> tuple[int, float, dict]:
        started = time.perf_counter()
        response = self.call("POST", "/tenants/default/query", json={"question": question})
        return response.status_code, time.perf_counter() - started, response.json()

    def documents(self) -> dict[str, dict]:
        return {d["title"]: d for d in self.call("GET", DOCS).json()}

    def wait(self, titles: list[str], minutes: float, while_waiting: Callable = lambda: None):
        """Until all are ready or failed. Returns them, and the seconds each one took."""
        started, took = time.monotonic(), {}
        while True:
            documents = self.documents()
            for title in titles:
                done = documents[title]["status"] in ("ready", "failed")
                if done and title not in took:
                    took[title] = time.monotonic() - started
            if len(took) == len(titles) or time.monotonic() - started > minutes * 60:
                return documents, took
            while_waiting()
            time.sleep(2)


def make_pdf(pages: int) -> bytes:
    """Real prose, different on every page, plus one fact per page to ask about."""
    corpus = "\n\n".join(
        path.read_text() for path in sorted((REPO_ROOT / "evals/corpus/kubernetes").glob("*.md"))
    )
    paragraphs = [
        " ".join(re.sub(r"[<>&`*_|#]", " ", part).split())
        for part in corpus.split("\n\n")
        if len(part) > 200
    ]
    styles, story, position = getSampleStyleSheet(), [], 0
    for page in range(1, pages + 1):
        story.append(Paragraph(f"Unit {page}", styles["Heading1"]))
        story.append(Paragraph(f"The inspection code of {unit(page)} is {code(page)}."))
        length = 0
        while length < 2200:
            paragraph = paragraphs[position % len(paragraphs)][:900]
            story.append(Paragraph(f"({page}.{position}) {paragraph}", styles["BodyText"]))
            position, length = position + 1, length + len(paragraph)
        story.append(PageBreak())
    buffer = io.BytesIO()
    SimpleDocTemplate(buffer).build(story)
    return buffer.getvalue()


def unit(page: int) -> str:
    """One distinctive word. fake_gemini can't tell "unit 2" from "unit 12" among hundreds of
    otherwise identical sentences, and search quality isn't what this test is about."""
    return f"KV{page:04d}"


def code(page: int) -> str:
    return f"QX{page * 7919 % 100_000:05d}"


def summary(seconds: list[float]) -> str:
    ordered = sorted(seconds)
    return (
        f"median {ordered[len(ordered) // 2]:.1f}s, "
        f"95% under {ordered[int(len(ordered) * 0.95)]:.1f}s, slowest {ordered[-1]:.1f}s"
    )


def worker_memory() -> float:
    """In MiB."""
    container = f"{PROJECT}-worker-1"
    command = ["docker", "stats", "--no-stream", "--format", "{{.MemUsage}}", container]
    usage = subprocess.run(command, capture_output=True, text=True).stdout.split("/")[0].strip()
    match = re.fullmatch(r"([\d.]+)([KMG])iB", usage)
    return float(match[1]) * {"K": 1 / 1024, "M": 1, "G": 1024}[match[2]] if match else 0


# --- The tests ---


def many_uploads(client: Client) -> None:
    print("\n20 uploads at once, then the same file 5 times at once")
    files = {f"note-{n}": f"# Note {n}\n\nLocker {n} belongs to team {n}." for n in range(20)}
    with ThreadPoolExecutor(20) as pool:
        codes = Counter(
            response.status_code
            for response in pool.map(
                lambda item: client.upload(f"{item[0]}.md", item[1].encode()), files.items()
            )
        )
        check(codes == {202: 20}, f"all accepted: {dict(codes)}")
        documents, took = client.wait(list(files), minutes=3)
        ready = sum(documents[title]["status"] == "ready" for title in files)
        check(ready == 20, f"{ready} of 20 ready after {max(took.values(), default=0):.0f}s")

        same = list(pool.map(lambda _: client.upload("same.md", b"# Same\n\nOnce."), range(5)))
    codes = Counter(response.status_code for response in same)
    # Uploading a file that is still waiting is accepted again, but stays one document.
    check(set(codes) <= {202, 409} and codes[202] >= 1, f"same file: {dict(codes)}")
    ids = {r.json()["id"] for r in same if r.status_code == 202}
    check(len(ids) == 1, "the same file became one document")
    client.wait(["same"], minutes=1)


def many_questions(client: Client) -> None:
    print("\n100 questions from 20 people at once (the model takes 1.5s)")
    with ThreadPoolExecutor(20) as pool:
        results = list(
            pool.map(lambda n: (n, *client.ask(f"Which team does locker {n} belong to?")),
                     [n % 20 for n in range(100)])
        )  # fmt: skip
    codes = Counter(status for _, status, _, _ in results)
    check(codes == {200: 100}, f"statuses: {dict(codes)}")
    right = sum(f"team {n}." in body.get("answer", "") for n, _, _, body in results)
    check(right == 100, f"{right} of 100 got the answer to their own question")
    times = [seconds for _, _, seconds, _ in results]
    check(max(times) < 5, summary(times))


def large_pdf(client: Client, pages: int) -> None:
    data = make_pdf(pages)
    print(f"\nA {pages}-page PDF ({len(data) / 1e6:.1f} MB), with other work going on meanwhile")
    check(client.upload("manual.pdf", data).status_code == 202, "accepted")
    time.sleep(5)
    client.upload("urgent.md", b"# Urgent\n\nThe fire drill is on Friday.")

    asked: list[tuple[int, float]] = []
    memory: list[float] = []

    def use_the_app() -> None:
        status, seconds, _ = client.ask("Which team does locker 7 belong to?")
        asked.append((status, seconds))
        memory.append(worker_memory())

    started = time.monotonic()
    _, took = client.wait(["urgent"], minutes=30, while_waiting=use_the_app)
    waited = took.get("urgent", 9999)
    check(waited < 60, f"a small file uploaded after it was ready in {waited:.0f}s")
    documents, _ = client.wait(["manual"], minutes=60, while_waiting=use_the_app)
    manual, minutes = documents["manual"], (time.monotonic() - started) / 60
    check(
        manual["status"] == "ready",
        f"{manual['status']} after {minutes:.1f} min, {manual['chunkCount']} chunks "
        f"{manual['error'] or ''}",
    )
    codes = Counter(status for status, _ in asked)
    check(codes[200] == len(asked), f"questions asked meanwhile: {dict(codes)}")
    check(True, summary([seconds for _, seconds in asked]))
    check(max(memory) < 4096, f"worker memory peaked at {max(memory):.0f} MiB")
    if manual["status"] != "ready":
        return

    wrong = []
    sample = sorted({1, 2, pages // 3, pages // 2, pages - 1, pages})
    for page in sample:
        _, _, body = client.ask(f"What is the inspection code of {unit(page)}?")
        cited = [citation["page"] for citation in body.get("citations", [])]
        if code(page) not in body.get("answer", "") or cited != [page]:
            wrong.append((page, cited))
    check(not wrong, f"facts found on the right page: {len(sample)} asked, wrong: {wrong}")

    started = time.monotonic()
    status = client.call("DELETE", f"{DOCS}/{manual['id']}").status_code
    check(status == 204, f"deleted in {time.monotonic() - started:.1f}s")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--pages", type=int, default=500)
    parser.add_argument("--keep", action="store_true", help="leave the stack running")
    args = parser.parse_args()
    os.environ["FRONTEND_ORIGINS"] = API

    user = User()
    try:
        print("starting the stack")
        compose("build", "gemini")
        compose("down", "--volumes")  # in case an earlier run was kept
        compose("up", "-d", "--wait", "db", "gemini", "api", "worker")
        seed = ["python", "-m", "app.seed", "--clerk-user-id", user.id, "--email", user.email]
        compose("exec", "-T", "api", *seed)
        user.sign_in()
        client = Client(user)
        many_uploads(client)
        many_questions(client)
        large_pdf(client, args.pages)
        print("\nembedding requests:", httpx2.get(f"{GEMINI}/stats").json())
        errors = re.findall(r"^\w*Error.*$", compose("logs", "api", "worker"), re.MULTILINE)
        check(not errors, f"no errors in the logs {errors[:3]}")
    finally:
        user.delete()
        if not args.keep:
            compose("down", "--volumes", "--rmi", "local")
    print(f"\n{len(failures)} failed" if failures else "\nall passed")
    raise SystemExit(bool(failures))


if __name__ == "__main__":
    main()
