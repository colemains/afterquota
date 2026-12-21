const get = id => document.getElementById(id);
const statusLine = get("status");
const send = message => chrome.runtime.sendMessage(message);

async function display(message = {type: "read"}) {
  const reply = await send(message);
  get("cancel").hidden = !reply.job;
  statusLine.textContent = reply.error || (reply.job
    ? "Scheduled for " + new Date(reply.job.when).toLocaleString()
    : "One scheduled chat at a time. Keep this browser profile available.");
  get("save").disabled = !!reply.job;
}

get("save").onclick = async () => {
  const [tab] = await chrome.tabs.query({active: true, currentWindow: true});
  await display({type: "schedule", url: tab?.url, when: Date.parse(get("when").value)});
};
get("cancel").onclick = () => display({type: "cancel"});
display();
