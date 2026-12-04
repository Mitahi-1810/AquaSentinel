"""Exercise rapid queue selection in a real browser using local Chrome DevTools."""
import argparse
import json
import subprocess
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

from websockets.sync.client import connect

CHECK = """
(async () => {
  const until = async condition => {
    for (let i = 0; i < 200; i++) {
      if (condition()) return;
      await new Promise(done => setTimeout(done, 25));
    }
    throw Error('Timed out waiting for the operator panel');
  };
  await until(() => document.querySelector('#detail h2'));
  const slow = 'DMA-MDP-007', selected = 'DMA-DHN-003';
  let release, held = false, delivered = false;
  const request = window.fetch.bind(window);
  window.fetch = async (path, options) => {
    const response = await request(path, options);
    if (path === '/api/dma/' + slow) {
      held = true;
      await new Promise(done => { release = done; });
      delivered = true;
    }
    return response;
  };
  const click = dma => document.querySelector('.qcard[data-dma="' + dma + '"]').click();
  const heading = () => document.querySelector('#detail h2')?.textContent || '';
  click(slow);
  await until(() => held);
  const oldActionsVisible = !!document.querySelector('#detail [data-to], #detail #openCase');
  click(selected);
  await until(() => heading().includes(selected));
  release();
  await until(() => delivered);
  await new Promise(done => setTimeout(done, 200));
  return {selected, heading: heading(), oldActionsVisible};
})()
"""


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("url")
    parser.add_argument("--chrome", default="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as profile:
        chrome = subprocess.Popen([args.chrome, "--headless", "--disable-gpu", "--disable-background-networking",
                                   "--remote-debugging-port=0", f"--user-data-dir={profile}", "about:blank"],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            port_file = Path(profile) / "DevToolsActivePort"
            for _ in range(200):
                if port_file.exists() and port_file.read_text().splitlines():
                    break
                time.sleep(0.05)
            port = port_file.read_text().splitlines()[0]
            with urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as response:
                target = next(t for t in json.load(response) if t["type"] == "page" and t["url"] == "about:blank")
            with connect(target["webSocketDebuggerUrl"]) as ws:
                ws.send(json.dumps({"id": 1, "method": "Page.enable"}))
                while json.loads(ws.recv(timeout=10)).get("id") != 1:
                    pass
                ws.send(json.dumps({"id": 2, "method": "Page.navigate", "params": {"url": args.url}}))
                while json.loads(ws.recv(timeout=15)).get("method") != "Page.loadEventFired":
                    pass
                ws.send(json.dumps({"id": 3, "method": "Runtime.evaluate", "params":
                                    {"expression": CHECK, "awaitPromise": True, "returnByValue": True}}))
                while True:
                    message = json.loads(ws.recv(timeout=20))
                    if message.get("id") == 3:
                        break
                assert "result" in message, message
                reply = message["result"]
                assert "exceptionDetails" not in reply, reply
                result = reply["result"]["value"]
                print(json.dumps(result, indent=2))
                assert result["selected"] in result["heading"] and not result["oldActionsVisible"]
        finally:
            chrome.terminate()
            chrome.wait(timeout=10)
