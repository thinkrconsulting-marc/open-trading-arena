"""Controleer het dashboard in lokaal headless Chromium zonder netwerkverkeer."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

PUBLIC = Path(__file__).resolve().parents[1] / "public"
STAMP = "2026-12-02T10:00:00Z"
STATUS = {
    "starting_cash_cents": 2000000, "cash_cents": 1579500, "equity_cents": 1999500,
    "fees_cents": 500, "trade_count": 1, "as_of": STAMP, "state": "active",
    "history": [{"at": STAMP, "equity_cents": 1999500}],
    "positions": [{"symbol": "TEST", "quantity": 0.005, "value_cents": 420000}],
    "quotes": {"TEST": {"bid": "84000", "ask": "84001", "observed_at": STAMP}},
}
FIXTURES = {
    "/api/status": STATUS,
    "/api/trades": {"trades": [{"at": STAMP, "side": "BUY", "symbol": "TEST",
                                  "quantity": 0.005, "price": 84000, "fee_cents": 500}]},
    "/api/events": {"events": [{"seq": 1, "at": STAMP, "type": "INTENT", "hash": "testhash",
                                 "data": {"decision": {"origin": "Testbron", "evidence_ids": ["item"]},
                                          "news": {"articles": [{"id": "item", "title": "Testkop",
                                              "url": "https://example.test/test", "published_at": STAMP}]}}}]},
}
VERIFY = """
addEventListener('load',async()=>{
  await refresh();
  const failures=[];
  const check=(flag,label)=>{if(!flag)failures.push(label)};
  check(byId('profit').textContent.includes('5,00'),'return');
  check(byId('error').hidden,'unexpected error');
  check(byId('trades-body').textContent.includes('TEST'),'trade');
  check(byId('quotes-body').textContent.includes('84.001'),'quote');
  check(byId('decision-origin').textContent==='Testbron','origin');
  check(byId('news-list').textContent.includes('Aangehaald in de beslissing'),'article');
  check(document.querySelectorAll('#chart circle').length===1,'real point');
  check(document.documentElement.scrollWidth <= window.innerWidth,'overflow');
  byId('trade-search').value='unknown';drawTrades();
  check(!byId('trades-empty').hidden && !byId('trades-body').children.length,'search');
  byId('trade-search').value='';drawTrades();
  const event=document.querySelector('#events-list details');
  event.open=true;event.dispatchEvent(new Event('toggle'));
  check(event.querySelector('pre').textContent.includes('testhash'),'audit');event.open=false;
  window.fetch=async()=>{throw new Error('test')};await refresh();
  check(!byId('error').hidden && byId('trade-count').textContent==='1','stale');
  byId('error').hidden=true;
  document.body.dataset.test=failures.length ? failures.join(','):'OK';
});
"""


def fixture_html():
    html = (PUBLIC / "index.html").read_text(encoding="utf-8")
    css = (PUBLIC / "dashboard.css").read_text(encoding="utf-8")
    js = "\n".join((PUBLIC / name).read_text(encoding="utf-8") for name in ["market.js", "dashboard.js"])
    icon = base64.b64encode((PUBLIC / "mark.svg").read_bytes()).decode()
    fetch = "window.fetch=async p=>({ok:true,json:async()=>(" + json.dumps(FIXTURES) + ")[p]});"
    return (html.replace('<script defer src="/dashboard.js"></script>', "")
            .replace('<script defer src="/market.js"></script>', "")
            .replace('<link rel="stylesheet" href="/dashboard.css">', "<style>" + css + "</style>")
            .replace("/mark.svg", "data:image/svg+xml;base64," + icon)
            .replace("</body>", "<script>" + fetch + js + VERIFY + "</script></body>"))


class DashboardTest(unittest.TestCase):
    def test_mobile_and_desktop(self):
        executable = os.environ.get("CHROME_PATH", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
        if not Path(executable).is_file():
            self.skipTest("Stel CHROME_PATH in op een Chromium-browser")
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            fixture = Path(folder) / "fixture.html"
            fixture.write_text(fixture_html(), encoding="utf-8")
            for size in ["1365,900", "390,844"]:
                with self.subTest(size=size):
                    options = [executable, "--headless=new", "--disable-gpu", "--disable-extensions",
                               "--no-sandbox", "--no-first-run", "--virtual-time-budget=2000",
                               "--user-data-dir=" + str(Path(folder) / "profile"), "--window-size=" + size]
                    if os.environ.get("DASHBOARD_SCREENSHOTS"):
                        target = Path(os.environ["DASHBOARD_SCREENSHOTS"]) / ("dashboard-" + size + ".png")
                        options.append("--screenshot=" + str(target))
                    output = subprocess.run(options + ["--dump-dom", fixture.as_uri()], capture_output=True,
                                            timeout=30, check=True)
                    self.assertIn(b'<body data-test="OK">', output.stdout,
                                  output.stderr.decode(errors="replace")[-1500:])


if __name__ == "__main__":
    unittest.main()
