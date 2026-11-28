/**
 * Тот же алгоритм свободных окон, что и в боте (salon_bot/slots.py).
 * Бот передаёт в Mini App занятость мастеров и текущее время салона в параметрах ссылки,
 * а приложение считает окна само — без своего сервера. Финальную проверку делает бот.
 */
import salon from '../data/salon.json';

export type Busy = Record<string, Record<string, [number, number][]>>;
export type Service = (typeof salon.services)[number];
export type Master = (typeof salon.masters)[number];

const WEEK = ['mon', 'tue', 'wed', 'thu', 'fri', 'sat', 'sun'] as const;
const toMin = (hhmm: string) => Number(hhmm.slice(0, 2)) * 60 + Number(hhmm.slice(3, 5));

export const key = (d: Date) =>
  `${d.getFullYear()}${String(d.getMonth() + 1).padStart(2, '0')}${String(d.getDate()).padStart(2, '0')}`;

export const hhmm = (min: number) => `${String(Math.floor(min / 60)).padStart(2, '0')}:${String(min % 60).padStart(2, '0')}`;

/** Текущее время салона: из ссылки бота (n=ГГГГММДДЧЧММ) или по часам браузера в его часовом поясе. */
export function salonNow(param: string | null): Date {
  if (param && /^\d{12}$/.test(param)) {
    const [y, mo, d, h, mi] = [0, 4, 6, 8, 10].map((i, k) => Number(param.slice(i, i + (k ? 2 : 4))));
    return new Date(y!, mo! - 1, d, h, mi);
  }
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: salon.salon.timezone,
    hourCycle: 'h23',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
    hour: '2-digit',
    minute: '2-digit',
  }).formatToParts(new Date());
  const v = (t: string) => Number(parts.find((p) => p.type === t)?.value);
  return new Date(v('year'), v('month') - 1, v('day'), v('hour'), v('minute'));
}

export function decodeBusy(param: string | null): Busy {
  if (!param) return {};
  try {
    const b64 = param.replace(/-/g, '+').replace(/_/g, '/');
    const bin = atob(b64 + '='.repeat((4 - (b64.length % 4)) % 4));
    return JSON.parse(new TextDecoder().decode(Uint8Array.from(bin, (c) => c.charCodeAt(0))));
  } catch {
    return {};
  }
}

export const mastersFor = (serviceId: string) => salon.masters.filter((m) => m.services.includes(serviceId));

/** Начала окон длиной duration в смене мастера, не пересекающихся с занятостью. */
export function freeSlots(day: Date, master: Master, duration: number, busy: Busy, now: Date): number[] {
  const shift = (master.schedule as Record<string, [string, string]>)[WEEK[(day.getDay() + 6) % 7]!];
  if (!shift) return [];
  const [start, end] = shift.map(toMin) as [number, number];
  const taken = busy[master.id]?.[key(day)] ?? [];
  const sameDay = key(day) === key(now);
  const earliest = sameDay ? now.getHours() * 60 + now.getMinutes() + salon.salon.lead : -1;
  const result: number[] = [];
  for (let t = start; t + duration <= end; t += salon.salon.step) {
    if (t >= earliest && taken.every(([a, b]) => t + duration <= a || t >= b)) result.push(t);
  }
  return result;
}

/** Окна для услуги: время → мастера, свободные в это время. master = null — любой. */
export function slotsFor(serviceId: string, masterId: string | null, day: Date, busy: Busy, now: Date) {
  const service = salon.services.find((s) => s.id === serviceId)!;
  const masters = masterId ? salon.masters.filter((m) => m.id === masterId) : mastersFor(serviceId);
  const map = new Map<number, string[]>();
  for (const m of masters) for (const t of freeSlots(day, m, service.duration, busy, now)) map.set(t, [...(map.get(t) ?? []), m.id]);
  return [...map.entries()].sort((a, b) => a[0] - b[0]);
}

export function days(now: Date): Date[] {
  return Array.from({ length: salon.salon.horizon }, (_, i) => new Date(now.getFullYear(), now.getMonth(), now.getDate() + i));
}

export { salon };
