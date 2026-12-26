from playwright.sync_api import sync_playwright
with sync_playwright() as p:
 b=p.chromium.launch(args=['--no-sandbox'])
 for width in (390,1280):
  page=b.new_page(viewport=dict(width=width,height=1000))
  page.goto('http://127.0.0.1:8765')
  for selector,n in [('mixed',96),('recheck',97),('delay',99),('recheck',100),('clean',100)]:
   page.locator('#recheck' if selector=='recheck' else f'[data-case={selector}]').click(timeout=2500)
   assert page.locator('#count').inner_text()==f'{n} / 100 verified'
   assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
  page.get_by_text('Connect MCP ↓').click()
  assert page.locator('#endpoint').inner_text()=='https://batchproof-mcp.onrender.com/mcp'
  page.context.grant_permissions(['clipboard-read','clipboard-write'])
  for selector,source in [('copyurl','endpoint'),('copyprompt','prompt')]:
   page.locator('#'+selector).click()
   page.wait_for_function("id=>document.getElementById(id).textContent.includes('Copied')",arg=selector,timeout=4000)
   assert page.evaluate("navigator.clipboard.readText()")==page.locator('#'+source).text_content()
  print(width,'ok')
  page.goto('http://127.0.0.1:8765/refunds/')
  for answers,score in [([0,1,1],3),([1,0,0],0)]:
   assert page.locator('#check').is_disabled()
   for i,choice in enumerate(answers):
    page.locator('#cases article').nth(i).locator('button').nth(choice).click()
   page.locator('#check').click()
   assert page.locator('#result').inner_text().startswith(f'{score} of 3')
   assert page.locator('.answer').count()==3
   assert page.evaluate('document.documentElement.scrollWidth<=innerWidth')
   page.locator('#reset').click()
  print(width,'refund challenge ok')
