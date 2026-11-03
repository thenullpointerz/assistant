/**
 * test_apps_script.js - Runs apps_script/Code.gs against a fake Google Calendar (offline, needs Node).
 *
 * Usage: node test/test_apps_script.js
 *
 * It does not talk to Google: CalendarApp, PropertiesService and ContentService are
 * replaced by small fakes, and the real Code.gs is executed on top of them.
 */

const fs = require('fs');
const path = require('path');
const vm = require('vm');

const SECRET = 'a-very-long-and-random-test-secret-0123456789';

// ---------- Fakes of the Google services ----------

class FakeEvent {
  constructor(id, title, start, end, options) {
    this.id = id;
    this.title = title;
    this.start = start;
    this.end = end;
    this.options = options || {};
    this.tags = {};
    this.reminders = [10]; // The calendar's default reminder.
    this.deleted = false;
  }
  getId() { return this.id; }
  getTitle() { return this.title; }
  getStartTime() { return this.start; }
  getEndTime() { return this.end; }
  isAllDayEvent() { return false; }
  getLocation() { return this.options.location || ''; }
  getDescription() { return this.options.description || ''; }
  getPopupReminders() { return this.reminders.slice(); }
  getTag(key) { return this.tags[key] === undefined ? null : this.tags[key]; }
  setTag(key, value) { this.tags[key] = value; return this; }
  removeAllReminders() { this.reminders = []; return this; }
  addPopupReminder(minutes) { this.reminders.push(minutes); return this; }
  deleteEvent() { this.deleted = true; }
}

class FakeCalendar {
  constructor() { this.events = []; this.nextId = 1; }
  getName() { return 'Test calendar'; }
  getTimeZone() { return 'America/Mexico_City'; }
  getEvents(start, end) {
    return this.events.filter(e => !e.deleted && e.start < end && e.end > start);
  }
  createEvent(title, start, end, options) {
    const event = new FakeEvent('evt' + this.nextId++ + '@google.com', title, start, end, options);
    this.events.push(event);
    return event;
  }
  getEventById(id) { return this.events.find(e => e.id === id && !e.deleted) || null; }
  addExisting(title, start, end) { // An event the user made by hand (no assistant tag).
    return this.createEvent(title, new Date(start), new Date(end));
  }
}

const calendar = new FakeCalendar();
const context = vm.createContext({
  CalendarApp: { getDefaultCalendar: () => calendar },
  PropertiesService: { getScriptProperties: () => ({ getProperty: key => (key === 'BOT_SECRET' ? SECRET : null) }) },
  ContentService: {
    MimeType: { JSON: 'application/json' },
    createTextOutput: text => ({ content: text, setMimeType() { return this; } }),
  },
  Logger: { log() {} },
  Date, JSON, Array, Number, String, isNaN, Math,
});
vm.runInContext(fs.readFileSync(path.join(__dirname, '..', 'apps_script', 'Code.gs'), 'utf8'), context);

const doPost = vm.runInContext('doPost', context);
const doGet = vm.runInContext('doGet', context);

function call(body) {
  const output = doPost({ postData: { contents: JSON.stringify(body) } });
  return { data: JSON.parse(output.content), raw: output.content };
}
const authed = (body) => call(Object.assign({ secret: SECRET }, body));

// ---------- A tiny test runner ----------

let failures = 0;
function expect(name, condition) {
  console.log((condition ? 'OK    ' : 'FAIL  ') + name);
  if (!condition) failures++;
}

// ---------- Authorization ----------

expect('a request without a secret is rejected', call({ action: 'info' }).data.error === 'unauthorized');
expect('a wrong secret is rejected', call({ secret: 'wrong', action: 'info' }).data.error === 'unauthorized');
expect('a secret of the right length but wrong characters is rejected',
  call({ secret: 'b' + SECRET.slice(1), action: 'info' }).data.error === 'unauthorized');
expect('a secret that is not a string is rejected', call({ secret: 12345, action: 'info' }).data.error === 'unauthorized');
expect('the right secret is accepted', authed({ action: 'info' }).data.ok === true);
expect('an unknown action is refused', authed({ action: 'explode' }).data.error === 'unknown action');
expect('broken JSON gives an error, not a crash', JSON.parse(doPost({ postData: { contents: '{not json' } }).content).ok === false);
expect('opening the URL in a browser shows nothing private', !JSON.parse(doGet().content).events && JSON.parse(doGet().content).ok === true);

// ---------- info ----------

const info = authed({ action: 'info' }).data;
expect('info returns the calendar time zone', info.timezone === 'America/Mexico_City');

// ---------- create ----------

const created = authed({
  action: 'create', title: 'Dentist', start: '2026-11-27T19:00:00.000Z', end: '2026-11-27T21:00:00.000Z',
  description: 'Bring the insurance card', location: 'Clinic', reminders_minutes: [4320, 60],
}).data;
expect('create succeeds', created.ok === true);
expect('the event is returned as stored', created.event.title === 'Dentist' && created.event.location === 'Clinic'
  && created.event.description === 'Bring the insurance card');
expect('the default reminder is replaced by the requested ones',
  JSON.stringify(created.event.reminders_minutes) === JSON.stringify([4320, 60]));
expect('the created event is tagged as made by the assistant', created.event.created_by_assistant === true);
expect('no conflicts for the first event', created.conflicts.length === 0);

const defaults = authed({ action: 'create', title: 'Keeps defaults', start: '2026-12-01T10:00:00Z', end: '2026-12-01T11:00:00Z' }).data;
expect('without reminders in the request, the calendar defaults are kept', JSON.stringify(defaults.event.reminders_minutes) === JSON.stringify([10]));

const none = authed({ action: 'create', title: 'No reminders', start: '2026-12-02T10:00:00Z', end: '2026-12-02T11:00:00Z', reminders_minutes: [] }).data;
expect('an empty reminder list removes all reminders', none.ok && none.event.reminders_minutes.length === 0);

const overlapping = authed({ action: 'create', title: 'Overlaps dentist', start: '2026-11-27T20:00:00Z', end: '2026-11-27T22:00:00Z' }).data;
expect('an overlapping event is reported as a conflict (and still created)',
  overlapping.ok && overlapping.conflicts.length === 1 && overlapping.conflicts[0].title === 'Dentist');

const long = authed({ action: 'create', title: 'Long notes', start: '2026-12-03T10:00:00Z', end: '2026-12-03T11:00:00Z', description: 'x'.repeat(9000) }).data;
expect('very long notes are cut', long.ok && calendar.events[calendar.events.length - 1].getDescription().length === 4000);

const base = { action: 'create', title: 'T', start: '2026-12-05T10:00:00Z', end: '2026-12-05T11:00:00Z' };
const bad = (changes) => authed(Object.assign({}, base, changes)).data.ok === false;
expect('an empty title is rejected', bad({ title: '   ' }));
expect('a title over 200 characters is rejected', bad({ title: 'x'.repeat(201) }));
expect('an end before the start is rejected', bad({ end: '2026-12-05T09:00:00Z' }));
expect('an end equal to the start is rejected', bad({ end: '2026-12-05T10:00:00Z' }));
expect('an unreadable date is rejected', bad({ start: 'next friday' }));
expect('a negative reminder is rejected', bad({ reminders_minutes: [-1] }));
expect('a reminder over 4 weeks is rejected', bad({ reminders_minutes: [40321] }));
expect('more than 5 reminders are rejected', bad({ reminders_minutes: [1, 2, 3, 4, 5, 6] }));
expect('a fractional reminder is rejected', bad({ reminders_minutes: [1.5] }));
expect('reminders that are not a list are rejected', bad({ reminders_minutes: '60' }));
expect('exactly 4 weeks is accepted', authed(Object.assign({}, base, { reminders_minutes: [40320] })).data.ok === true);

// ---------- list ----------

const listed = authed({ action: 'list', start: '2026-11-27T00:00:00Z', end: '2026-11-28T00:00:00Z' }).data;
expect('list returns the events of the range', listed.ok && listed.events.length === 2);
calendar.addExisting('Birthday (made by hand)', '2026-11-29T10:00:00Z', '2026-11-29T11:00:00Z');
const hand = authed({ action: 'list', start: '2026-11-29T00:00:00Z', end: '2026-11-30T00:00:00Z' }).data.events[0];
expect('events made by hand are not marked as the assistant\'s', hand.created_by_assistant === false);
expect('an end before the start is rejected in list', authed({ action: 'list', start: '2026-11-28T00:00:00Z', end: '2026-11-27T00:00:00Z' }).data.ok === false);
expect('a range over 62 days is rejected', authed({ action: 'list', start: '2026-01-01T00:00:00Z', end: '2026-04-01T00:00:00Z' }).data.ok === false);

// ---------- delete ----------

const target = authed({ action: 'create', title: 'Delete me', start: '2026-12-10T10:00:00Z', end: '2026-12-10T11:00:00Z' }).data.event;
expect('an event the assistant created can be deleted', authed({ action: 'delete', id: target.id }).data.ok === true);
expect('and it is really gone', calendar.getEventById(target.id) === null);
const handEvent = calendar.events.find(e => e.getTitle() === 'Birthday (made by hand)');
const refused = authed({ action: 'delete', id: handEvent.getId() }).data;
expect('an event made by hand can NEVER be deleted', refused.ok === false && refused.error.indexOf('refused') === 0);
expect('and it is still there', calendar.getEventById(handEvent.getId()) !== null);
expect('deleting an unknown id is an error', authed({ action: 'delete', id: 'nope@google.com' }).data.error === 'event not found');
expect('deleting without an id is an error', authed({ action: 'delete' }).data.ok === false);

// ---------- The secret never leaks ----------

const outputs = [call({ secret: 'wrong', action: 'info' }), authed({ action: 'info' }), authed({ action: 'nope' }),
  authed({ action: 'create', title: '' }), authed({ action: 'list', start: 'x', end: 'y' })];
expect('the secret never appears in any response', outputs.every(o => o.raw.indexOf(SECRET) === -1));

console.log('');
if (failures) {
  console.log(failures + ' check(s) FAILED');
  process.exit(1);
}
console.log('All Apps Script checks passed.');
