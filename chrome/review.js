const port = chrome.runtime.connect();
const approve = document.querySelector('#approve');
const cancel = document.querySelector('#cancel');
const status = document.querySelector('#status');
const list = document.querySelector('#pages');
let origins;
function stop(text) {
  status.textContent = text;
  approve.hidden = true;
  cancel.textContent = 'סגירה';
  cancel.onclick = () => window.close();
}
port.onMessage.addListener(message => {
  if (message.pages) {
    origins = message.origins;
    for (const {name,url} of message.pages) {
      const li = document.createElement('li');
      const address = document.createElement('bdi');
      address.dir = "ltr";
      address.textContent = url;
      li.append(name, address);
      list.append(li);
    }
    status.textContent = 'אפשר לאשר את הכתובות המוצגות או לבטל את הבקשה.';
    approve.disabled = false;
  } else if (message.error) stop(message.error);
  else if (message.done) stop('הייבוא הועבר למחשב. תוצאת בניית העיתון תופיע במסוף.');
  else if (message.name) status.textContent = 'קריאת כתבה ' + (message.index+1) + ' מתוך ' + list.children.length + ' · ' + message.name;
});
cancel.onclick = () => {
  port.postMessage({cancel:true});
  stop('הבקשה בוטלה.');
};
approve.onclick = async () => {
  approve.disabled = true;
  try {
    if (await chrome.permissions.request({origins})) {
      if (approve.hidden) {
        await chrome.permissions.remove({origins});
        return;
      }
      port.postMessage({approve:true});
      return;
    }
  } catch { /* Treat permission errors as denial. */ }
  cancel.onclick();
};
