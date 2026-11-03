/**
 * Calendar bridge for the personal assistant (Google Apps Script web app).
 *
 * It runs with YOUR Google account, so it needs no Google Cloud project and no
 * billing. The bot sends it small JSON requests; every request must carry the
 * secret stored in the script property BOT_SECRET.
 *
 * Actions: info, list, create, delete.
 *  - create tags the events it makes (created_by_assistant), and delete refuses
 *    to remove anything without that tag. Your other events can never be deleted.
 *  - The secret is NOT in this code: it lives in Project Settings > Script properties.
 *
 * Setup is described in the README ("Calendar (Google Apps Script)").
 */

const TAG = 'created_by_assistant';
const MAX_REMINDER_MINUTES = 40320; // Google Calendar's limit: 4 weeks.
const MAX_REMINDERS = 5;
const MAX_RANGE_DAYS = 62;
const MAX_EVENTS = 100;

function doPost(e) {
  try {
    const request = JSON.parse(e.postData.contents);
    if (!isAuthorized_(request.secret)) {
      return json_({ ok: false, error: 'unauthorized' });
    }
    switch (request.action) {
      case 'info': return json_(info_());
      case 'list': return json_(list_(request));
      case 'create': return json_(create_(request));
      case 'delete': return json_(delete_(request));
      default: return json_({ ok: false, error: 'unknown action' });
    }
  } catch (error) {
    return json_({ ok: false, error: String(error) });
  }
}

// Opening the URL in a browser shows nothing private.
function doGet() {
  return json_({ ok: true, message: 'Assistant calendar bridge. Requests must be POST.' });
}

// Run this once from the editor so Google asks you to authorize calendar access.
function authorize() {
  Logger.log('Calendar: ' + CalendarApp.getDefaultCalendar().getName());
}

function isAuthorized_(secret) {
  const expected = PropertiesService.getScriptProperties().getProperty('BOT_SECRET');
  if (!expected || typeof secret !== 'string' || secret.length !== expected.length) return false;
  let difference = 0; // Compare every character: no early exit.
  for (let i = 0; i < expected.length; i++) {
    difference |= expected.charCodeAt(i) ^ secret.charCodeAt(i);
  }
  return difference === 0;
}

function json_(object) {
  return ContentService.createTextOutput(JSON.stringify(object)).setMimeType(ContentService.MimeType.JSON);
}

function serialize_(event) {
  return {
    id: event.getId(),
    title: event.getTitle(),
    start: event.getStartTime().toISOString(),
    end: event.getEndTime().toISOString(),
    all_day: event.isAllDayEvent(),
    location: event.getLocation() || '',
    description: (event.getDescription() || '').substring(0, 500),
    reminders_minutes: event.getPopupReminders(),
    created_by_assistant: event.getTag(TAG) === '1',
  };
}

function info_() {
  const calendar = CalendarApp.getDefaultCalendar();
  return { ok: true, timezone: calendar.getTimeZone(), calendar: calendar.getName() };
}

function list_(request) {
  const start = new Date(request.start);
  const end = new Date(request.end);
  if (isNaN(start) || isNaN(end) || end <= start) return { ok: false, error: 'invalid range' };
  if (end - start > MAX_RANGE_DAYS * 86400000) return { ok: false, error: 'range too long' };
  const events = CalendarApp.getDefaultCalendar().getEvents(start, end).slice(0, MAX_EVENTS);
  return { ok: true, events: events.map(serialize_) };
}

function create_(request) {
  const title = String(request.title || '').trim();
  const start = new Date(request.start);
  const end = new Date(request.end);
  if (!title || title.length > 200) return { ok: false, error: 'invalid title' };
  if (isNaN(start) || isNaN(end) || end <= start) return { ok: false, error: 'invalid start or end' };

  const reminders = request.reminders_minutes;
  if (reminders !== undefined) {
    if (!Array.isArray(reminders) || reminders.length > MAX_REMINDERS) return { ok: false, error: 'invalid reminders' };
    for (const minutes of reminders) {
      if (!Number.isInteger(minutes) || minutes < 0 || minutes > MAX_REMINDER_MINUTES) {
        return { ok: false, error: 'invalid reminder: ' + minutes };
      }
    }
  }

  const calendar = CalendarApp.getDefaultCalendar();
  const conflicts = calendar.getEvents(start, end).map(serialize_); // Looked up before creating.

  const options = {};
  if (request.description) options.description = String(request.description).substring(0, 4000);
  if (request.location) options.location = String(request.location).substring(0, 300);
  const event = calendar.createEvent(title, start, end, options);
  event.setTag(TAG, '1');

  if (reminders !== undefined) { // Left out = keep the calendar's default reminders.
    event.removeAllReminders();
    reminders.forEach(function (minutes) { event.addPopupReminder(minutes); });
  }
  return { ok: true, event: serialize_(event), conflicts: conflicts };
}

function delete_(request) {
  const event = CalendarApp.getDefaultCalendar().getEventById(String(request.id || ''));
  if (!event) return { ok: false, error: 'event not found' };
  if (event.getTag(TAG) !== '1') return { ok: false, error: 'refused: that event was not created by the assistant' };
  event.deleteEvent();
  return { ok: true };
}
