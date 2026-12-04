"""Load the running operator UI in headless Chrome and check its rendered contents."""
import argparse
import json
import subprocess
import tempfile
from html.parser import HTMLParser


class CommandPage(HTMLParser):
    def __init__(self):
        super().__init__()
        self.queue = []
        self.headings = []
        self.in_heading = False
        self.text = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "qcard" in attrs.get("class", "").split():
            self.queue.append(attrs["data-dma"])
        if tag == "h2":
            self.in_heading = True

    def handle_data(self, data):
        if self.in_heading:
            self.headings.append(data)
        self.text.append(data.strip())

    def handle_endtag(self, tag):
        if tag == "h2":
            self.in_heading = False


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--chrome", default="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as profile:
        result = subprocess.run([args.chrome, "--headless", "--disable-gpu", "--disable-background-networking",
                                 f"--user-data-dir={profile}", "--virtual-time-budget=4000",
                                 "--dump-dom", args.url], check=True, capture_output=True, text=True, timeout=45)
    page = CommandPage()
    page.feed(result.stdout)
    assert len(set(page.queue)) == 8 and page.queue[0] == "DMA-GUL-014", page.queue
    assert any(page.queue[0] in heading for heading in page.headings), page.headings
    factors = ["Loss likelihood", "Impact", "Citizen signal", "Hydraulic stress", "SLA / WO urgency"]
    assert all(label in page.text for label in factors)
    print(json.dumps({"queue": page.queue, "detail": page.headings, "visible_factor_labels": factors}, indent=2))
