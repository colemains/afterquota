// Local wall clock. Reject missing and repeated times at timezone transitions.
function localMinute(value) {
  const parts = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})$/.exec(value);
  if (!parts) throw Error("Enter a local date and time.");
  const [, year, month, day, hour, minute] = parts.map(Number);
  const when = new Date(year, month - 1, day, hour, minute).getTime();
  if (!Number.isFinite(when) || minuteText(when) !== value)
    throw Error("That time does not exist on this PC.");
  for (const delta of [-120, -90, -60, -30, 30, 60, 90, 120]) {
    if (minuteText(when + delta * 60000) === value)
      throw Error("That clock time occurs twice. Pick an unambiguous time.");
  }
  return when;
}

function minuteText(time) {
  const d = new Date(time);
  return new Date(time - d.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function resetTime(input, now = Date.now()) {
  const text = input.toLowerCase().replace(/\s+/g, " ").trim();
  const invalid = () => {
    throw Error("Paste one reset phrase, like “resets at 9:15 PM” or “try again in 45 minutes”.");
  };
  if (!text || text.length > 500) invalid();
  const cue = /\b(?:resets?|try again|available again|retry)\b/g;
  const cues = [...text.matchAll(cue)];
  if (cues.length !== 1) invalid();
  const prefix = text.slice(0, cues[0].index);
  if (/\d:\d|\b(?:today|tomorrow|yesterday|in \d+|next|on)\b/.test(prefix)) invalid();
  const phrase = text
    .slice(cues[0].index + cues[0][0].length)
    .replace(/[.!]$/, "")
    .trim();
  const duration =
    /^in (?:(\d{1,2}) *(?:hours?|hrs?|h) *)?(?:(\d{1,3}) *(?:minutes?|mins?|m))?$/.exec(phrase);
  let reset;
  if (duration) {
    const hours = Number(duration[1] || 0),
      minutes = Number(duration[2] || 0);
    if (!(hours + minutes) || (hours && minutes >= 60)) invalid();
    reset = now + (hours * 60 + minutes) * 60000;
  } else {
    const clock = /^(?:(today|tomorrow) )?(?:(?:at|after) )?(\d{1,2}):(\d{2})(?: ?(am|pm))?$/.exec(
      phrase,
    );
    if (!clock) invalid();
    const [, day, h, m, period] = clock;
    if (Number(m) > 59 || (period ? +h < 1 || +h > 12 : +h > 23 || h.length !== 2)) invalid();
    const hour = period ? (+h % 12) + (period === "pm" ? 12 : 0) : +h;
    const date = new Date(now);
    if (day === "tomorrow") date.setDate(date.getDate() + 1);
    reset = localMinute(
      minuteText(date).slice(0, 10) + "T" + String(hour).padStart(2, "0") + ":" + m,
    );
    if (reset <= now)
      throw Error("That time has passed today. Include “tomorrow” if the notice says tomorrow.");
  }
  const due = Math.ceil(reset / 60000) * 60000 + 120000;
  if (due > now + 86400000) throw Error("The buffered time is more than 24 hours away.");
  localMinute(minuteText(due));
  return { reset, due };
}
