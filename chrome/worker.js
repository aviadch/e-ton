import {readBatch} from './batch.js';

chrome.action.onClicked.addListener(() => chrome.tabs.create({url: chrome.runtime.getURL("review.html")}));

// The worker owns cleanup even when the reader closes the approval page mid-import.
chrome.runtime.onConnect.addListener(ui => {
  if (ui.sender?.url !== chrome.runtime.getURL("review.html")) return;
  const local = chrome.runtime.connectNative("org.eton.reader");
  let pages, origins;
  let cancelled = false, running = false, finished = false, cleanupFailed = false;
  const send = message => { if (!cancelled) ui.postMessage(message); };
  ui.onDisconnect.addListener(() => {
    cancelled = true;
    if (!running) local.disconnect();
  });
  local.onDisconnect.addListener(() => {
    const error = chrome.runtime.lastError?.message;
    if (!finished) send({error: error || 'אין בקשת ייבוא פעילה. יש להפעיל את הפקודה במחשב תחילה.'});
    cancelled = true;
  });
  local.onMessage.addListener(message => {
    if (message.received) {
      finished = true;
      if (cleanupFailed) send({error:"הכתבות הועברו, אך הסרת ההרשאות נכשלה. יש לבדוק את הרשאות התוסף ב־Chrome."});
      else send({done:true});
      return;
    }
    if (pages || !message.pages?.length) return;
    pages = message.pages;
    origins = [...new Set(pages.map(page => new URL(page.url).origin + "/*"))];
    send({pages,origins});
  });
  ui.onMessage.addListener(async message => {
    if (message.cancel) {
      cancelled = true;
      if (!running) local.postMessage({cancelled:true});
      return;
    }
    if (message.approve !== true || !pages || running || cancelled) return;
    running = true;
    let response = {cancelled:true};
    try {
      if (await chrome.permissions.contains({origins})) {
        response = await readBatch(pages,chrome,() => cancelled,
          (index,name) => send({index,name}));
      }
    } finally {
      try {
        await chrome.permissions.remove({origins});
      } catch {
        cleanupFailed = true;
      }
      if (cancelled) local.disconnect();
      else local.postMessage(response);
    }
  });
});
