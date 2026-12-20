/* An in-memory Morning check API for the Playwright run (C8): today, the
   ribbon, the trend, the breakdown, the activity, the digest, the exports,
   acknowledge, occurrences, results and flips. Typed against the generated
   schema. By default the data reads like production (screenshots use it).
   With hostile: true one client and one job carry a script tag and an img
   onerror, and an activity entry, the client's notes, a flip and the digest
   carry more (javascript: links included), so a page proves it escapes them;
   a screenshot of that data says hostile in its name.
   Install after installFakeApi: Playwright tries the newest route first, so
   the acknowledge, occurrences and results routes win over the jobs route. */
import type { Page, Route } from '@playwright/test';

import type { components } from '../src/api/schema';
import { HARBOURSIDE, WHITMORE, SEED_JOBS, type FakeStore } from './fakeApi';

type ClientOut = components['schemas']['ClientOut'];
type DashboardToday = components['schemas']['DashboardToday'];
type AttentionItem = components['schemas']['AttentionItem'];
type Ribbon = components['schemas']['Ribbon'];
type RibbonOccurrence = components['schemas']['RibbonOccurrence'];
type TrendDay = components['schemas']['TrendDay'];
type Breakdown = components['schemas']['Breakdown'];
type ActivityItem = components['schemas']['ActivityItem'];
type DigestPreview = components['schemas']['DigestPreview'];
type OccurrenceOut = components['schemas']['OccurrenceOut'];
type ResultOut = components['schemas']['ResultOut'];
type FlipOut = components['schemas']['FlipOut'];
type MessageDetail = components['schemas']['MessageDetail'];
type Problem = components['schemas']['Problem'];

const PROBLEM_HEADERS = { 'content-type': 'application/problem+json', 'x-request-id': 'req-7c41d2' };
const CSV_HEADERS = { 'content-type': 'text/csv; charset=utf-8' };
/** The exports start with a byte-order mark so Excel reads UTF-8. */
const BOM = String.fromCharCode(0xfeff);

export const HOSTILE_CLIENT_ID = 'c1000000-0000-4000-8000-00000000c0de';
export const HOSTILE_CLIENT_NAME = 'Blue Fern <script>window.__pwned = 1</script> Studio';
export const HOSTILE_JOB_ID = 'j1000000-0000-4000-8000-00000000c0de';
export const HOSTILE_JOB_NAME = 'Nightly <img src=x onerror="window.__pwned = 2"> copy';
export const HOSTILE_MESSAGE_ID = 'm1000000-0000-4000-8000-00000000c0de';
/** A javascript: link as text: an activity summary and the hostile client's notes carry it. */
export const HOSTILE_LINK = '<a href="javascript:window.__pwned = 9">open</a>';
/** An img onerror as text: an alias of the hostile client and a flip reason carry it. */
export const HOSTILE_IMG = '<img src=x onerror="window.__pwned = 10">';
export const HOSTILE_FLIP_REASON = `No result by the deadline ${HOSTILE_IMG}`;
/** The same client and job (same ids) with production-looking names. */
export const CLEAN_CLIENT_NAME = 'Lakeside Architects';
export const CLEAN_JOB_NAME = 'Nightly file copy';

/** The hostile client as the clients API answers it, for a spec that seeds
 *  installFakeApi with it (with hostileJob(null) as its job). */
export const HOSTILE_CLIENT: ClientOut = {
  id: HOSTILE_CLIENT_ID,
  name: HOSTILE_CLIENT_NAME,
  notes: `Call the office first. ${HOSTILE_LINK}`,
  aliases: ['Blue Fern', `BF ${HOSTILE_IMG}`],
  archived: false,
  created_at: '2026-11-01T09:00:00Z',
  job_count: 0,
  status_counts: {},
  worst_state: null,
};

const VEEAM = SEED_JOBS[0];
const SQL = SEED_JOBS[1];
const SYNOLOGY = SEED_JOBS[2];
const COVE = SEED_JOBS[3];

function iso(date: Date): string {
  return date.toISOString();
}

function at(base: Date, hours: number): string {
  return iso(new Date(base.getTime() + hours * 3_600_000));
}

function ok(route: Route, body: unknown, status = 200) {
  return route.fulfill({ status, contentType: 'application/json', body: JSON.stringify(body) });
}

function problem(route: Route, status: number, title: string, detail?: string) {
  const body: Problem = { type: 'about:blank', title, status, detail: detail ?? null, request_id: 'req-7c41d2', errors: null };
  return route.fulfill({ status, headers: PROBLEM_HEADERS, body: JSON.stringify(body) });
}

function dateKey(date: Date): string {
  const pad = (n: number) => String(n).padStart(2, '0');
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

export interface DashboardStore {
  today: DashboardToday;
  ribbon: Ribbon;
  readonly trend: TrendDay[];
  readonly activity: ActivityItem[];
  readonly occurrences: OccurrenceOut[];
  readonly flips: FlipOut[];
  readonly calls: { readonly method: string; readonly url: string }[];
  /** The window of the night, so a spec can speak about it. */
  readonly night: { readonly from: string; readonly to: string; readonly morning: string };
}

export interface DashboardOptions {
  /** The night window starts here (18:00 yesterday, local, by default). */
  readonly nightStart?: Date;
  /** Nothing expected yet: the first-run state. */
  readonly empty?: boolean;
  /** Every dashboard route answers 503. */
  readonly broken?: boolean;
  /** The jobs store of installFakeApi, so an acknowledge is seen there too. */
  readonly fake?: FakeStore;
  /** The script-carrying names, links and digest (never for a plain screenshot). */
  readonly hostile?: boolean;
  /** Further silent jobs on the needs-attention list (a long night). */
  readonly extraAttention?: number;
}

// Neutral office names for a long needs-attention list.
const EXTRA_CLIENTS = ['Alder Street Pharmacy', 'Brookfield Architects', 'Calder Veterinary Group', 'Dunmore Accountancy', 'Elmwood Dental Care', 'Fernhill Logistics', 'Glenrock Surveyors', 'Hartley Physiotherapy', 'Ivybridge Opticians', 'Juniper Lane Nursery', 'Kestrel Print Works', 'Linden Family Law', 'Marlow Garden Centre', 'Northgate Insurance', 'Oakridge Engineering', 'Pinecrest Clinic', 'Quayside Studios', 'Rowan Estates', 'Saltmarsh Brewing', 'Thornbury Travel'];

function extraAttention(start: Date, count: number): AttentionItem[] {
  return Array.from({ length: count }, (_, index) => ({
    client_id: `c9000000-0000-4000-8000-${String(index).padStart(12, '0')}`,
    client_name: EXTRA_CLIENTS[index % EXTRA_CLIENTS.length] ?? 'Office',
    job_id: `j9000000-0000-4000-8000-${String(index).padStart(12, '0')}`,
    job_name: index % 2 === 0 ? 'File server to NAS' : 'Mailbox export',
    state: 'missed' as const,
    expected_by: at(start, 9 + (index % 3) * 0.5),
    last_success_at: at(start, -24 - index),
    raw_message_id: null,
    acknowledged_at: null,
  }));
}

function nightOf(start: Date) {
  return { from: iso(start), to: at(start, 18), morning: at(start, 13.5) };
}

export function buildRibbon(start: Date, problemsOnly: boolean, names: DashboardNames = CLEAN): Ribbon {
  const night = nightOf(start);
  const run = (hours: number, state: RibbonOccurrence['state'], deadlineHours: number, resultHours: number | null): RibbonOccurrence => ({
    scheduled_for: at(start, hours),
    deadline: at(start, deadlineHours),
    state,
    result_at: resultHours === null ? null : at(start, resultHours),
  });
  const clients = [
    {
      id: HOSTILE_CLIENT_ID,
      name: names.client,
      jobs: [{ id: HOSTILE_JOB_ID, name: names.job, occurrences: [run(5, 'missed', 10.5, null)] }],
    },
    {
      id: HARBOURSIDE.id,
      name: HARBOURSIDE.name,
      jobs: [
        { id: VEEAM?.id ?? '', name: VEEAM?.name ?? '', occurrences: [run(5, 'verified', 10.5, 5.7)] },
        { id: SQL?.id ?? '', name: SQL?.name ?? '', occurrences: [run(3, 'verified', 4.5, 3.2), run(7.5, 'overdue', 9, null), run(15.5, 'pending', 17, null)] },
      ],
    },
    {
      id: WHITMORE.id,
      name: WHITMORE.name,
      jobs: [
        { id: SYNOLOGY?.id ?? '', name: SYNOLOGY?.name ?? '', occurrences: [run(6, 'failed', 9, 6.7)] },
        { id: COVE?.id ?? '', name: COVE?.name ?? '', occurrences: [run(6, 'warning', 8, 6.3), run(12, 'verified', 14, 12.1)] },
      ],
    },
  ];
  const kept = problemsOnly
    ? clients
        .map((client) => ({ ...client, jobs: client.jobs.filter((job) => job.occurrences.some((item) => ['warning', 'failed', 'overdue', 'missed'].includes(item.state))) }))
        .filter((client) => client.jobs.length > 0)
    : clients;
  return { window: { from: night.from, to: night.to }, morning_line_at: night.morning, clients: kept };
}

export function buildToday(start: Date, names: DashboardNames = CLEAN): DashboardToday {
  const spark = (last: number) => [3, 4, 4, 5, 3, 4, 6, 5, 4, 4, 5, 6, 5, last];
  const attention: AttentionItem[] = [
    { client_id: HOSTILE_CLIENT_ID, client_name: names.client, job_id: HOSTILE_JOB_ID, job_name: names.job, state: 'missed', expected_by: at(start, 10.5), last_success_at: at(start, -40), raw_message_id: null, acknowledged_at: null },
    { client_id: HARBOURSIDE.id, client_name: HARBOURSIDE.name, job_id: SQL?.id ?? '', job_name: SQL?.name ?? '', state: 'overdue', expected_by: at(start, 9), last_success_at: at(start, 3.2), raw_message_id: null, acknowledged_at: null },
    { client_id: WHITMORE.id, client_name: WHITMORE.name, job_id: SYNOLOGY?.id ?? '', job_name: SYNOLOGY?.name ?? '', state: 'failed', expected_by: at(start, 9), last_success_at: at(start, -18), raw_message_id: HOSTILE_MESSAGE_ID, acknowledged_at: at(start, 14) },
    { client_id: WHITMORE.id, client_name: WHITMORE.name, job_id: COVE?.id ?? '', job_name: COVE?.name ?? '', state: 'warning', expected_by: at(start, 8), last_success_at: null, raw_message_id: HOSTILE_MESSAGE_ID, acknowledged_at: null },
  ];
  return {
    generated_at: iso(new Date()),
    stats: {
      verified: { value: 9, delta_vs_yesterday: 2, spark14: spark(9) },
      failed: { value: 1, delta_vs_yesterday: -1, spark14: spark(1) },
      silent: { value: 2, delta_vs_yesterday: 1, spark14: spark(2) },
      unmatched: { value: 3, delta_vs_yesterday: 0, spark14: spark(3) },
      paused: { value: 2, delta_vs_yesterday: 0, spark14: Array<number>(14).fill(2) },
    },
    coverage: { verified: 9, expected: 13, ratio: 0.6923 },
    attention,
    heartbeat: { at: iso(new Date()), age_seconds: 20, stale: false },
  };
}

function emptyToday(): DashboardToday {
  const zero = { value: 0, delta_vs_yesterday: 0, spark14: [] as number[] };
  return {
    generated_at: iso(new Date()),
    stats: { verified: zero, failed: zero, silent: zero, unmatched: zero, paused: zero },
    coverage: { verified: 0, expected: 0, ratio: null },
    attention: [],
    heartbeat: { at: iso(new Date()), age_seconds: 20, stale: false },
  };
}

export function buildTrend(days: number, empty: boolean): TrendDay[] {
  const items: TrendDay[] = [];
  const today = new Date();
  for (let back = days - 1; back >= 0; back -= 1) {
    const date = new Date(today.getFullYear(), today.getMonth(), today.getDate() - back);
    items.push(empty ? { date: dateKey(date), verified: 0, failed: 0, silent: 0 } : { date: dateKey(date), verified: 8 + (back % 4), failed: back % 3 === 0 ? 1 : 0, silent: back % 5 === 0 ? 2 : 0 });
  }
  return items;
}

function buildBreakdown(by: 'vendor' | 'client', names: DashboardNames): Breakdown {
  if (by === 'client') {
    return {
      by,
      items: [
        { key: HARBOURSIDE.id, label: HARBOURSIDE.name, verified: 120, failed: 4, silent: 6 },
        { key: WHITMORE.id, label: WHITMORE.name, verified: 80, failed: 9, silent: 3 },
        { key: HOSTILE_CLIENT_ID, label: names.client, verified: 20, failed: 0, silent: 9 },
      ],
    };
  }
  return {
    by,
    items: [
      { key: 'veeam-br', label: 'Veeam', verified: 140, failed: 6, silent: 3 },
      { key: 'synology-abb', label: 'Synology', verified: 60, failed: 7, silent: 8 },
      { key: 'none', label: '', verified: 20, failed: 0, silent: 7 },
    ],
  };
}

function buildActivity(start: Date, names: DashboardNames): ActivityItem[] {
  return [
    { id: 'a1', at: at(start, 14), kind: 'flip', summary: `${names.job} (${names.client}): ok to missed`, ref_kind: 'job', ref_id: HOSTILE_JOB_ID },
    { id: 'a2', at: at(start, 6.7), kind: 'ingest', summary: `Message received in Veeam reports: parsed${names.activityTail}`, ref_kind: 'message', ref_id: HOSTILE_MESSAGE_ID },
    { id: 'a3', at: at(start, 6.3), kind: 'flip', summary: `${COVE?.name ?? ''} (${WHITMORE.name}): ok to warning`, ref_kind: 'job', ref_id: COVE?.id ?? '' },
    { id: 'a4', at: at(start, -2), kind: 'config', summary: 'Job pause', ref_kind: 'job', ref_id: SYNOLOGY?.id ?? '' },
    { id: 'a5', at: at(start, -5), kind: 'config', summary: 'Client create', ref_kind: 'client', ref_id: HARBOURSIDE.id },
  ];
}

export const DIGEST: DigestPreview = {
  date: dateKey(new Date()),
  subject: `Morning check ${dateKey(new Date())}: 1 failed, 2 silent, 1 warning, 9 verified <script>window.__pwned = 13</script> <img src=x onerror="window.__pwned = 14">`,
  html: `<!doctype html><html><body style="margin:0;padding:24px;font-family:sans-serif;background:#f4f6f9"><h1 style="font-size:22px;margin:0 0 8px">Morning check, ${dateKey(new Date())}</h1><p style="margin:0 0 16px">9 verified, 1 failed, 2 silent, 1 warning.</p><p style="margin:0 0 16px"><a href="javascript:document.body.innerHTML = 'pwned'">Open the dashboard</a></p><table role="presentation" style="border-collapse:collapse"><tr><td style="padding:6px 12px;border:1px solid #ddd">${HOSTILE_JOB_NAME.replace(/</g, '&lt;').replace(/>/g, '&gt;')}</td><td style="padding:6px 12px;border:1px solid #ddd">Missed</td></tr></table><script>document.body.innerHTML = "pwned"; window.parent.__pwned = 3</script><img src="x" onerror="document.body.innerHTML = 'pwned'"></body></html>`,
  text: `Morning check, ${dateKey(new Date())}\n9 verified, 1 failed, 2 silent, 1 warning.\n<script>alert(1)</script>\n`,
};

/** The digest as a production install sends it. */
export const CLEAN_DIGEST: DigestPreview = {
  date: dateKey(new Date()),
  subject: `Morning check ${dateKey(new Date())}: 1 failed, 2 silent, 1 warning, 9 verified`,
  html: `<!doctype html><html><body style="margin:0;padding:24px;font-family:sans-serif;background:#f4f6f9"><h1 style="font-size:22px;margin:0 0 8px">Morning check, ${dateKey(new Date())}</h1><p style="margin:0 0 16px">9 verified, 1 failed, 2 silent, 1 warning.</p><p style="margin:0 0 16px"><a href="https://checkorca.example.com/">Open the dashboard</a></p><table role="presentation" style="border-collapse:collapse"><tr><td style="padding:6px 12px;border:1px solid #ddd">${CLEAN_JOB_NAME} (${CLEAN_CLIENT_NAME})</td><td style="padding:6px 12px;border:1px solid #ddd">Missed</td></tr></table></body></html>`,
  text: `Morning check, ${dateKey(new Date())}\n9 verified, 1 failed, 2 silent, 1 warning.\n${CLEAN_JOB_NAME} (${CLEAN_CLIENT_NAME}): missed\n`,
};

interface DashboardNames {
  readonly client: string;
  readonly job: string;
  /** Appended to the ingest activity summary. */
  readonly activityTail: string;
  readonly flipReason: string;
  readonly digest: DigestPreview;
}

const CLEAN: DashboardNames = { client: CLEAN_CLIENT_NAME, job: CLEAN_JOB_NAME, activityTail: '', flipReason: 'No result by the deadline', digest: CLEAN_DIGEST };
const HOSTILE: DashboardNames = { client: HOSTILE_CLIENT_NAME, job: HOSTILE_JOB_NAME, activityTail: ` ${HOSTILE_LINK}`, flipReason: HOSTILE_FLIP_REASON, digest: DIGEST };

function rawMessage(start: Date, hostile: boolean): MessageDetail {
  const subject = hostile ? '[Failed] <script>window.__pwned = 5</script> Synology ABB' : `[Failed] ${CLEAN_JOB_NAME} - ${CLEAN_CLIENT_NAME}`;
  return {
    id: HOSTILE_MESSAGE_ID,
    inbox_id: 'i1000000-0000-4000-8000-000000000001',
    client_id: WHITMORE.id,
    received_at: at(start, 6.7),
    message_id: '<synology-failed@backup.example.com>',
    size: 2_048,
    parse_state: 'parsed',
    parsed_at: at(start, 6.8),
    parse_pack_id: 'synology-abb',
    parse_reason: null,
    parse_path: null,
    parse_skipped: [],
    subject,
    sender: hostile ? 'Synology <abb@backup.example.com>' : 'File backup <backup@backup.example.com>',
    headers: [{ name: 'Subject', value: subject }],
    text: hostile
      ? 'Task: Synology ABB\nStatus: Failed\n<script>window.__pwned = 6</script>\n<img src=x onerror="window.__pwned = 7">\n<a href="javascript:window.__pwned = 8">open</a>\n'
      : `Job: ${CLEAN_JOB_NAME}\nClient: ${CLEAN_CLIENT_NAME}\nStatus: Failed\nError: disk full on the copy target\n`,
    text_truncated: false,
    results: [],
  };
}

export async function installDashboardApi(page: Page, options: DashboardOptions = {}): Promise<DashboardStore> {
  const start = options.nightStart ?? (() => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1, 18, 0, 0);
  })();
  const empty = options.empty ?? false;
  const names = options.hostile ? HOSTILE : CLEAN;
  const store: DashboardStore = {
    today: empty ? emptyToday() : (() => {
      const today = buildToday(start, names);
      return options.extraAttention ? { ...today, attention: [...today.attention, ...extraAttention(start, options.extraAttention)] } : today;
    })(),
    ribbon: empty ? { ...buildRibbon(start, false, names), clients: [] } : buildRibbon(start, false, names),
    trend: buildTrend(30, empty),
    activity: empty ? [] : buildActivity(start, names),
    occurrences: [],
    flips: [],
    calls: [],
    night: nightOf(start),
  };
  // Runs of the hostile job over the last 30 days and its flips.
  for (let back = 29; back >= 0; back -= 1) {
    const day = new Date(start.getTime() - back * 86_400_000);
    const state: OccurrenceOut['state'] = back === 0 ? 'missed' : back % 7 === 0 ? 'failed' : back % 5 === 0 ? 'warning' : 'verified';
    store.occurrences.push({ job_id: HOSTILE_JOB_ID, scheduled_for: at(day, 5), deadline: at(day, 10.5), state, result_id: state === 'missed' ? null : `r-${back}`, note: state === 'failed' ? 'disk full' : null });
  }
  store.flips.push(
    { id: 'f1', job_id: HOSTILE_JOB_ID, client_id: HOSTILE_CLIENT_ID, from_state: 'ok', to_state: 'missed', reason: names.flipReason, at: at(start, 10.5) },
    { id: 'f2', job_id: HOSTILE_JOB_ID, client_id: HOSTILE_CLIENT_ID, from_state: 'unknown', to_state: 'ok', reason: 'First verified run', at: at(start, -29 * 24 + 6) },
    { id: 'f3', job_id: SQL?.id ?? '', client_id: HARBOURSIDE.id, from_state: 'ok', to_state: 'warning', reason: 'Finished with warnings', at: at(start, 4) },
  );

  const record = (route: Route) => {
    const url = new URL(route.request().url());
    store.calls.push({ method: route.request().method(), url: url.pathname + url.search });
    return url;
  };
  const broken = (route: Route) => (options.broken ? problem(route, 503, 'Service Unavailable', 'The database did not answer in time.') : null);

  await page.route('**/api/v1/dashboard/today', (route) => {
    record(route);
    return broken(route) ?? ok(route, { ...store.today, generated_at: iso(new Date()) });
  });
  await page.route('**/api/v1/dashboard/ribbon**', (route) => {
    const url = record(route);
    const problemsOnly = url.searchParams.get('problems_only') === 'true';
    return broken(route) ?? ok(route, empty ? store.ribbon : buildRibbon(start, problemsOnly, names));
  });
  await page.route('**/api/v1/dashboard/trend**', (route) => {
    record(route);
    return broken(route) ?? ok(route, { items: store.trend });
  });
  await page.route('**/api/v1/dashboard/breakdown**', (route) => {
    const url = record(route);
    const by = url.searchParams.get('by') === 'client' ? 'client' : 'vendor';
    return broken(route) ?? ok(route, empty ? { by, items: [] } : buildBreakdown(by, names));
  });
  await page.route('**/api/v1/activity**', (route) => {
    const url = record(route);
    const kind = url.searchParams.get('kind');
    const cursor = url.searchParams.get('cursor');
    const items = store.activity.filter((item) => !kind || item.kind === kind);
    if (cursor === 'page2') {
      return ok(route, { items: items.slice(3), next_cursor: null });
    }
    return broken(route) ?? ok(route, { items: items.slice(0, 3), next_cursor: items.length > 3 ? 'page2' : null });
  });
  await page.route('**/api/v1/digest/preview**', (route) => {
    record(route);
    return broken(route) ?? ok(route, names.digest);
  });
  await page.route('**/api/v1/exports/day.csv**', (route) => {
    const url = record(route);
    const date = url.searchParams.get('date') ?? dateKey(new Date());
    return route.fulfill({ status: 200, headers: { ...CSV_HEADERS, 'content-disposition': `attachment; filename="day-${date}.csv"` }, body: `${BOM}date,client,job,kind,parser_pack_id,scheduled_for,deadline,state,note,result_status,started_at,finished_at,received_at\r\n${date},${HARBOURSIDE.name},Veeam nightly,backup,veeam-br,${at(start, 5)},${at(start, 10.5)},verified,,success,,,\r\n` });
  });
  await page.route('**/api/v1/exports/history.csv**', (route) => {
    record(route);
    return route.fulfill({ status: 200, headers: { ...CSV_HEADERS, 'content-disposition': 'attachment; filename="history.csv"' }, body: `${BOM}date,client,job,kind,parser_pack_id,scheduled_for,deadline,state,note,result_status,started_at,finished_at,received_at\r\n` });
  });
  await page.route(/\/api\/v1\/clients\/[^/]+\/export\.csv/, (route) => {
    const url = record(route);
    const id = url.pathname.split('/')[4] ?? '';
    return route.fulfill({ status: 200, headers: { ...CSV_HEADERS, 'content-disposition': `attachment; filename="client-${id}.csv"` }, body: `${BOM}record,client,job,at,state,status\r\nclient,${HARBOURSIDE.name},,2026-11-01T09:00:00Z,active,\r\n` });
  });
  await page.route(/\/api\/v1\/jobs\/[^/]+\/acknowledge/, (route) => {
    const url = record(route);
    if (!route.request().headers()['x-csrf-token']) {
      return problem(route, 403, 'Forbidden', 'Missing CSRF token.');
    }
    const id = url.pathname.split('/')[4] ?? '';
    const now = iso(new Date());
    store.today = { ...store.today, attention: store.today.attention.map((item) => (item.job_id === id ? { ...item, acknowledged_at: now } : item)) };
    const stored = options.fake?.jobs.find((item) => item.id === id);
    if (stored) {
      stored.acknowledged_at = now;
      return ok(route, stored);
    }
    if (id === HOSTILE_JOB_ID) {
      return ok(route, hostileJob(now, names));
    }
    return problem(route, 404, 'Job not found');
  });
  await page.route(/\/api\/v1\/jobs\/[^/]+\/occurrences/, (route) => {
    const url = record(route);
    const id = url.pathname.split('/')[4] ?? '';
    return ok(route, { items: id === HOSTILE_JOB_ID ? store.occurrences : [], next_cursor: null });
  });
  await page.route(/\/api\/v1\/jobs\/[^/]+\/results/, (route) => {
    const url = record(route);
    const id = url.pathname.split('/')[4] ?? '';
    const results: ResultOut[] =
      id === HOSTILE_JOB_ID
        ? [{ id: 'r-1', job_id: id, client_hint: names.client, job_name: names.job, status: 'failed', started_at: at(start, -19), finished_at: at(start, -18.5), received_at: at(start, -18.4), raw_message_id: HOSTILE_MESSAGE_ID, run_id: 'run-7', details: { error: 'disk full' } }]
        : [];
    return ok(route, { items: results, next_cursor: null });
  });
  await page.route(`**/api/v1/jobs/${HOSTILE_JOB_ID}`, (route) => {
    record(route);
    return ok(route, hostileJob(store.today.attention.find((item) => item.job_id === HOSTILE_JOB_ID)?.acknowledged_at ?? null, names));
  });
  await page.route('**/api/v1/flips**', (route) => {
    const url = record(route);
    const jobId = url.searchParams.get('job_id');
    const clientId = url.searchParams.get('client_id');
    const items = store.flips.filter((flip) => (!jobId || flip.job_id === jobId) && (!clientId || flip.client_id === clientId));
    return ok(route, { items, next_cursor: null });
  });
  await page.route(`**/api/v1/messages/${HOSTILE_MESSAGE_ID}`, (route) => {
    record(route);
    return ok(route, rawMessage(start, options.hostile ?? false));
  });
  return store;
}

export function hostileJob(acknowledgedAt: string | null, names: DashboardNames = HOSTILE): components['schemas']['JobOut'] {
  return {
    id: HOSTILE_JOB_ID,
    client_id: HOSTILE_CLIENT_ID,
    client_name: names.client,
    name: names.job,
    kind: 'backup',
    parser_pack_id: 'veeam-br',
    match_key: 'Nightly copy',
    schedule_kind: 'daily',
    schedule_expr: '23:00',
    timezone: 'Europe/Lisbon',
    max_runtime_minutes: 360,
    grace_minutes: 120,
    escalate_minutes: 30,
    attribution_basis: 'finished',
    warning_policy: 'warning_is_attention',
    consecutive_failures_to_alert: 1,
    ping_url: 'https://checkorca.example.com/api/v1/ping/tokenc0de',
    enabled: true,
    paused_until: null,
    archived: false,
    state: 'missed',
    state_since: new Date().toISOString(),
    last_success_at: new Date(Date.now() - 40 * 3_600_000).toISOString(),
    acknowledged_at: acknowledgedAt,
    created_at: '2026-11-02T10:00:00Z',
    updated_at: '2026-11-02T10:00:00Z',
  };
}
