import json
import os
import re
import subprocess
from playwright.sync_api import sync_playwright

SHOP = 'https://www.ciaccolab.it/shop'
PRODUCTS = {
    'Gianduja': '/shop/p/panettone-amaro-ng8wd-l4asc',
    'Albicocca e Cioccolato': '/shop/p/panettone-amaro-ng8wd',
    'Amaro': '/shop/p/panettone-amaro',
    'Milano': '/shop/p/panettone-amaro-ng8wd-paa3w',
}

EXTRACT = '''(path) => {
  const links = [...document.querySelectorAll('a[href]')].filter(a => {
    try { return new URL(a.href, location.href).pathname.replace(/\\/$/, '') === path; }
    catch { return false; }
  });
  const matches = [];
  for (const link of links) {
    for (let card = link; card && card !== document.body; card = card.parentElement) {
      const weights = [...card.querySelectorAll('select')].flatMap(s => [...s.options].filter(o => /^500\\s*g$/i.test(o.value.trim())).map(o => ({s,o})));
      if (!weights.length) continue;
      if (weights.length !== 1) break;
      const other = [...card.querySelectorAll('a[href]')].some(a => {
        const p = new URL(a.href, location.href).pathname.replace(/\\/$/, '');
        return p.startsWith('/shop/p/') && p !== path;
      });
      if (other) break;
      const {s,o} = weights[0];
      matches.push({label:o.textContent.trim(), disabled:o.disabled || s.disabled || !!o.closest('optgroup[disabled]')});
      break;
    }
  }
  return matches;
}'''

def classify(matches):
    if not matches:
        return 'unknown'
    states = set()
    for m in matches:
        label = ' '.join(m['label'].split()).lower()
        if m['disabled'] or re.search(r'esaurito|sold out|non disponibile|out of stock', label):
            states.add('sold_out')
        elif re.fullmatch(r'500\s*g', label):
            states.add('available')
        else:
            states.add('unknown')
    return states.pop() if len(states) == 1 else 'unknown'

def gh(*args):
    return subprocess.check_output(['gh', *args], text=True).strip()

def main():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(locale='it-IT')
        response = page.goto(SHOP, wait_until='domcontentloaded', timeout=45000)
        if response is None or response.status >= 400:
            raise RuntimeError(f'Shop HTTP error: {response.status if response else None}')
        page.wait_for_function("""() => [...document.querySelectorAll('select option')].some(o => /^500\\s*g$/i.test(o.value.trim()))""", timeout=30000)
        page.wait_for_timeout(1500)
        states = {name: classify(page.evaluate(EXTRACT, path)) for name, path in PRODUCTS.items()}
        browser.close()
    print(json.dumps(states, ensure_ascii=False), flush=True)
    if os.getenv('DRY_RUN') == '1':
        if 'unknown' in states.values():
            raise RuntimeError('At least one product could not be verified')
        return
    repo = os.environ['GITHUB_REPOSITORY']
    issues = json.loads(gh('issue', 'list', '--repo', repo, '--state', 'open', '--limit', '100', '--json', 'number,title'))
    for name, state in states.items():
        title = f'Ciacco: {name} 500 g disponibile'
        existing = [i for i in issues if i['title'] == title]
        if state == 'available' and not existing:
            print(gh('issue', 'create', '--repo', repo, '--title', title, '--body', f'Il selettore del formato 500 g nello shop Ciacco indica disponibilità. Verifica e acquista qui: https://www.ciaccolab.it{PRODUCTS[name]}\n\nLa disponibilità può cambiare rapidamente.'))
        elif state == 'sold_out':
            for i in existing:
                print(gh('issue', 'close', str(i['number']), '--repo', repo))
    if 'unknown' in states.values():
        raise RuntimeError('Some variants were not verifiable; existing alerts were not reset for those variants.')

if __name__ == '__main__':
    main()
