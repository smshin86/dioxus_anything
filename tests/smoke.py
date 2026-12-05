import html
import json
import os
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
SUFFIX = ".exe" if os.name == "nt" else ""


def command(*args, check=True):
    return subprocess.run(args, cwd=ROOT, check=check, text=True, capture_output=True)


class OriginalApi(BaseHTTPRequestHandler):
    def do_GET(self):
        params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        text = params["text"][0]
        if not text.strip():
            status, value = 422, {"error": "text is required"}
        else:
            status, value = 200, {"text": text, "words": len(text.split())}
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_):
        pass


@contextmanager
def original_api():
    with ThreadingHTTPServer(("127.0.0.1", 0), OriginalApi) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}/summarize"
        finally:
            server.shutdown()
            thread.join()


@contextmanager
def generated_app(binary):
    env = {**os.environ, "DIOXUS_ANYTHING_BIND": "127.0.0.1:0"}
    with subprocess.Popen([binary], env=env, stdout=subprocess.PIPE, text=True) as app:
        try:
            prefix = "Dioxus app listening at "
            address = app.stdout.readline().strip()
            assert address.startswith(prefix), address
            yield address.removeprefix(prefix)
        finally:
            app.terminate()
            app.wait(timeout=10)


def exercise(cli, target, scratch, original, options, trailing, expected_error):
    baseline = scratch / "baseline.json"
    app = scratch / "app"
    text = "한글 <script> & spaces"
    record = [cli, "record", "--project", original, *options,
              "--case", text, "--case=", "--out", baseline, *trailing]
    command(*record)
    original_baseline = baseline.read_bytes()
    assert command(*record, check=False).returncode == 1
    assert baseline.read_bytes() == original_baseline

    convert = [cli, "convert", original, *options, "--label", "Text summary", "--out", app, *trailing]
    command(*convert)
    assert command(*convert, check=False).returncode == 1
    build = command("cargo", "build", "--locked", "--manifest-path", app / "Cargo.toml", "--target-dir", target, check=False)
    assert build.returncode == 0, build.stderr
    with generated_app(target / "debug" / f"converted-dioxus-app{SUFFIX}") as url:
        result = command(cli, "verify", baseline, "--app", url).stdout
        assert "Verified 2 case(s)" in result and expected_error in result, result
        with urlopen(url + "/?" + urlencode({"input": text}), timeout=5) as response:
            page = response.read().decode()
        assert "Text summary" in page and '<form' in page and '<script>' not in page, page
        assert text in html.unescape(page), page
        with urlopen(url + "/?input=", timeout=5) as response:
            error_page = response.read().decode()
        assert "text is required" in error_page and expected_error in error_page, error_page
        changed = json.loads(original_baseline)
        changed["cases"][0]["outcome"]["body"] = {"changed": True}
        baseline.write_text(json.dumps(changed))
        replay = command(cli, "verify", baseline, "--app", url, check=False)
        assert replay.returncode == 1 and "JSON match: false" in replay.stdout, replay.stdout


def main():
    target = ROOT / "target"
    command("cargo", "build", "--locked", "--target-dir", target)
    cli = target / "debug" / f"dioxus-anything{SUFFIX}"
    with TemporaryDirectory(prefix="dioxus-anything-test-") as temporary:
        scratch = Path(temporary)
        source = scratch / "sources"
        source.mkdir()
        for marker in ("Cargo.toml", "composer.json", "go.mod", "pom.xml", "build.zig"):
            (source / marker).touch()
        report = json.loads(command(cli, "analyze", source).stdout)
        assert {item["language"] for item in report["sources"]} == {"Rust", "PHP", "Go", "Java (Maven)", "Zig"}
        http_case = scratch / "http"
        http_case.mkdir()
        with original_api() as url:
            exercise(cli, target, http_case, source, ["--url", url, "--query", "text"], [], "HTTP 422")
        print("HTTP adapter: source, Dioxus form, replay and mismatch detection pass")
        command_case = scratch / "command"
        command_case.mkdir()
        assert json.loads(command(cli, "analyze", command_case).stdout)["sources"] == []
        example = ROOT / "examples" / "command-json" / "summarize.py"
        exercise(cli, target, command_case, command_case, ["--program", sys.executable], ["--", example], "Exit 2")
        print("Command adapter: unclassified source, Dioxus form, replay and mismatch detection pass")


if __name__ == "__main__":
    main()
