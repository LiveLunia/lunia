/** IANA timezone helpers shared by Actor perception timezone and Application display timezone. */

export const COMMON_IANA_TIMEZONES = [
  'UTC',
  'Asia/Shanghai',
  'Asia/Hong_Kong',
  'Asia/Taipei',
  'Asia/Tokyo',
  'Asia/Singapore',
  'Europe/London',
  'Europe/Berlin',
  'America/New_York',
  'America/Los_Angeles',
] as const

export function getBrowserTimezone(): string {
  try {
    const tz = Intl.DateTimeFormat().resolvedOptions().timeZone
    if (tz && isValidIanaTimezone(tz)) return tz
  } catch {
    // Fallback to UTC when Intl timeZone is unavailable
  }
  return 'UTC'
}

export function isValidIanaTimezone(value: string): boolean {
  const tz = value.trim()
  if (!tz) return false
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: tz })
    return true
  } catch {
    return false
  }
}

export function formatIsoInTimezone(
  iso: string,
  timeZone: string,
  opts?: { includeMs?: boolean; includeDate?: boolean },
): string {
  const date = new Date(iso)
  if (Number.isNaN(date.getTime())) return iso

  const safeTz = isValidIanaTimezone(timeZone) ? timeZone.trim() : 'UTC'
  const includeMs = opts?.includeMs ?? true
  const includeDate = opts?.includeDate ?? false

  try {
    const parts = new Intl.DateTimeFormat('en-GB', {
      timeZone: safeTz,
      year: includeDate ? 'numeric' : undefined,
      month: includeDate ? '2-digit' : undefined,
      day: includeDate ? '2-digit' : undefined,
      hour: '2-digit',
      minute: '2-digit',
      second: '2-digit',
      hourCycle: 'h23',
    }).formatToParts(date)

    const get = (type: Intl.DateTimeFormatPartTypes) =>
      parts.find((p) => p.type === type)?.value ?? '00'

    const clock = `${get('hour')}:${get('minute')}:${get('second')}`
    const ms = includeMs ? `.${String(date.getMilliseconds()).padStart(3, '0')}` : ''
    if (includeDate) {
      return `${get('year')}-${get('month')}-${get('day')} ${clock}${ms}`
    }
    return `${clock}${ms}`
  } catch {
    const pad = (n: number, len = 2) => String(n).padStart(len, '0')
    const clock = `${pad(date.getUTCHours())}:${pad(date.getUTCMinutes())}:${pad(date.getUTCSeconds())}`
    return includeMs ? `${clock}.${pad(date.getUTCMilliseconds(), 3)}` : clock
  }
}
