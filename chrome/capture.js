// Serialized by chrome.scripting into an isolated world. Keep this function self-contained.
export function readArticle({url, selectors}) {
  const current = new URL(location.href);
  const approved = new URL(url);
  current.hash = approved.hash = "";
  if (current.href !== approved.href) return {url, error: "redirect"};

  const visible = el => el && !el.closest('[hidden],[aria-hidden="true"],[inert]') &&
    el.checkVisibility({opacityProperty: true, visibilityProperty: true});
  if ([...document.querySelectorAll('[data-paywall="locked"],.paywall-block,.paywall-overlay,[role=dialog][aria-modal=true]')].some(visible))
    return {url, error: "gated"};

  const rules = selectors.selector ? [selectors.selector] :
    [selectors.body_selector, '[itemprop="articleBody"]', '.article-body', '.article-content', 'article'];
  let root;
  for (const rule of rules.filter(Boolean)) {
    const matches = [...document.querySelectorAll(rule)].filter(visible);
    if (matches.length === 1) { root = matches[0]; break; }
  }
  if (!root) return {url, error: "body"};

  const clean = value => (value || '').replace(/\s+/gu, ' ').trim();
  const first = (rule, container = document) => rule && [...container.querySelectorAll(rule)].find(visible);
  const text = el => clean(el?.textContent);
  const article = root.closest('article') || root;
  const title = text(first(selectors.headline_selector) || first('h1', article) || first('h1'));
  if (!title) return {url, error: "headline"};
  const lead = text(first(selectors.lead_selector));
  const allText = rule => {
    if (!rule) return '';
    const seen = [];
    for (const el of document.querySelectorAll(rule)) {
      if (!visible(el)) continue;
      const value = text(el);
      if (value && !seen.includes(value)) seen.push(value);
    }
    return seen.join(', ');
  };
  const author = allText(selectors.author_selector)
    || text(first('[rel="author"],[itemprop="author"],.byline', article))
    || clean(document.querySelector('meta[name="author"]')?.content);
  const stamp = first('time', article);
  const date = clean(document.querySelector('meta[property="article:published_time"]')?.content || stamp?.dateTime || text(stamp));

  const blocks = [];
  let pending = '';
  function flush() {
    const value = clean(pending);
    if (value) blocks.push(['p', value]);
    pending = '';
  }
  function visit(node) {
    if (node.nodeType === Node.TEXT_NODE) { pending += node.nodeValue; return; }
    if (node.nodeType !== Node.ELEMENT_NODE) return;
    if (node.matches('script,style,noscript,iframe,nav,aside,footer,form,button,figure,svg,video,canvas,template,dialog,header time,.advertisement,.ad,.related,.share,.byline,[rel=author],.wp-caption,.sharedaddy,[class*=Outbrain],.comments,.recommendations,.social-share,.originalLaunchDate')) return;
    if (node.tagName === 'BR') { pending += ' '; return; }
    if (!visible(node) && getComputedStyle(node).display !== 'contents') return;
    const heading = /^H[1-6]$/.test(node.tagName);
    const boundary = heading || node.matches('p,div,li,section,blockquote,pre,tr,td,th,header,main');
    if (boundary) flush();
    for (const child of node.childNodes) visit(child);
    if (heading) {
      const value = clean(pending);
      if (value && value !== title) blocks.push(['h2', value]);
      pending = '';
    } else if (boundary) flush();
  }
  visit(root);
  flush();
  if (!blocks.some(([tag,value]) => tag === 'p' && value !== lead))
    return {url, error: "empty"};
  return {url,title,author,date,lead,blocks};
}
