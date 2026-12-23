import {readArticle} from './capture.js';

const delay = ms => new Promise(resolve => setTimeout(resolve, ms));

async function capture(page, api, cancelled) {
  const tab = await api.tabs.create({url: "about:blank", active: false});
  try {
    await api.tabs.update(tab.id, {url:page.url});
    const deadline = Date.now() + 20000;
    while (Date.now() < deadline && !cancelled()) {
      const current = await api.tabs.get(tab.id);
      if (current.status === 'complete' && current.url && current.url !== 'about:blank') {
        const [{result}] = await api.scripting.executeScript({
          target: {tabId: tab.id}, func: readArticle, args: [page],
        });
        if (!result.error || !['body','headline','empty'].includes(result.error)) return result;
      }
      await delay(400);
    }
    return {url:page.url,error:'timeout'};
  } finally {
    await api.tabs.remove(tab.id).catch(() => {});
  }
}

export async function readBatch(pages, api, cancelled, update) {
  const results = [];
  for (const page of pages) {
    if (cancelled()) return {cancelled:true};
    update(results.length, page.name);
    try {
      results.push(await capture(page, api, cancelled));
    } catch {
      results.push({url:page.url,error:'unavailable'});
    }
  }
  return cancelled() ? {cancelled:true} : {results};
}
