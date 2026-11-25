"""Diagnostic: why does the 'Message' click time out? Read-only, sends nothing."""
import sys, os
from playwright.sync_api import sync_playwright

CODE = sys.argv[1] if len(sys.argv) > 1 else "HMKS5MDFYR"
HERE = os.path.dirname(os.path.abspath(__file__))
PROFILE = os.path.join(HERE, ".pw-profile")

PROBE = r"""
() => {
  const out = [];
  const els = Array.from(document.querySelectorAll('button, a'));
  for (const el of els) {
    const txt = (el.innerText || '').trim();
    if (!/message/i.test(txt) && !/message/i.test(el.getAttribute('aria-label') || '')) continue;
    const r = el.getBoundingClientRect();
    let hit = '';
    if (r.width && r.height) {
      const cx = r.left + r.width / 2, cy = r.top + r.height / 2;
      const top = document.elementFromPoint(cx, cy);
      hit = top ? (top.tagName + '.' + (top.className || '').toString().slice(0, 40)
                   + ' | ' + (top.innerText || '').trim().slice(0, 30)) : 'null';
      hit += (top && (top === el || el.contains(top))) ? '  <<CLICKABLE>>' : '  <<BLOCKED>>';
    }
    out.push({tag: el.tagName, text: txt.slice(0, 40),
              aria: (el.getAttribute('aria-label') || '').slice(0, 60),
              rect: [Math.round(r.left), Math.round(r.top), Math.round(r.width), Math.round(r.height)],
              inViewport: r.top >= 0 && r.bottom <= window.innerHeight,
              hit: hit});
  }
  return {vp: [window.innerWidth, window.innerHeight],
          dialogs: document.querySelectorAll('[role=dialog]').length,
          msgList: !!document.querySelector('[data-testid="message-list"]'),
          items: out};
}
"""

with sync_playwright() as pw:
    ctx = pw.chromium.launch_persistent_context(PROFILE, headless=False)
    page = ctx.pages[0] if ctx.pages else ctx.new_page()
    url = f"https://www.airbnb.com/hosting/reservations/details/{CODE}"
    page.goto(url, wait_until="domcontentloaded", timeout=60_000)
    page.wait_for_timeout(4_000)
    print("LANDED:", page.url, flush=True)
    pwi = page.query_selector("input[type='password']")
    print("password input visible:", bool(pwi and pwi.is_visible()), flush=True)
    info = page.evaluate(PROBE)
    print("viewport:", info["vp"], "dialogs:", info["dialogs"], "msgList:", info["msgList"], flush=True)
    for it in info["items"]:
        print("  -", it, flush=True)
    page.screenshot(path=os.path.join(HERE, "diag_before_click.png"))
    btn = page.query_selector("button:has-text('Message')")
    print("query_selector button:has-text('Message') ->", bool(btn), flush=True)
    if btn:
        print("   text:", (btn.inner_text() or "").strip()[:60], flush=True)
        try:
            btn.click(timeout=8000)
            print("CLICK OK", flush=True)
        except Exception as e:
            print("CLICK FAILED >>>", flush=True)
            print(str(e), flush=True)
            print("<<< end", flush=True)
    page.wait_for_timeout(2500)
    page.screenshot(path=os.path.join(HERE, "diag_after_click.png"))
    print("AFTER URL:", page.url, "dialogs:",
          page.evaluate("() => document.querySelectorAll('[role=dialog]').length"), flush=True)
    ctx.close()
print("DONE", flush=True)
