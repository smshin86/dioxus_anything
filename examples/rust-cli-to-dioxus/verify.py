from html.parser import HTMLParser
from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory


class QuoteOutput(HTMLParser):
    def __init__(self):
        super().__init__()
        self.in_output = False
        self.values = []

    def handle_starttag(self, tag, attrs):
        if tag == "output":
            self.in_output = True

    def handle_endtag(self, tag):
        if tag == "output":
            self.in_output = False

    def handle_data(self, data):
        if self.in_output:
            self.values.append(data)


def verify(target_dir):
    project = Path(__file__).resolve().parent
    manifest = project / "Cargo.toml"
    cargo = ["cargo", "build", "--locked", "--manifest-path", manifest,
             "--workspace", "--features", "dioxus-quote/ssr", "--target-dir", target_dir]
    subprocess.run(cargo, check=True)

    suffix = ".exe" if os.name == "nt" else ""
    legacy_cli = target_dir / "debug" / f"legacy-quote{suffix}"
    dioxus_ssr = target_dir / "debug" / f"dioxus-quote{suffix}"
    cases = {0: 0, 1: 1250, 9: 11250, 10: 11250, 11: 12375, 4294967295: 4831838206875}
    for quantity, expected in cases.items():
        cli = subprocess.check_output([legacy_cli, str(quantity)], text=True).strip()
        rendered = QuoteOutput()
        rendered.feed(subprocess.check_output([dioxus_ssr, str(quantity)], text=True))
        if [cli] != rendered.values or cli != str(expected):
            raise SystemExit(f"Quantity {quantity}: CLI={cli}, Dioxus={rendered.values}, expected={expected}")
        print(f"{quantity}: {cli} cents (CLI = Dioxus SSR)")


if __name__ == "__main__":
    with TemporaryDirectory(prefix="dioxus-quote-") as target:
        verify(Path(target))
