/** "2026-12-29" -> "29.12.2026" (null/empty -> "—") */
export function formatDate(isoDate: string | null | undefined): string {
  if (!isoDate) return '—'
  const date = isoDate.length === 10 ? new Date(`${isoDate}T00:00:00`) : new Date(isoDate)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleDateString('de-DE')
}

/** ISO timestamp -> "29.12.2026, 14:05" */
export function formatDateTime(isoDateTime: string | null | undefined): string {
  if (!isoDateTime) return '—'
  const date = new Date(isoDateTime)
  if (Number.isNaN(date.getTime())) return '—'
  return date.toLocaleString('de-DE', {
    day: '2-digit',
    month: '2-digit',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  })
}

/** Initials for avatars, e.g. "Max Mustermann" -> "MM" */
export function initials(name: string | null | undefined): string {
  const parts = (name ?? '').split(' ').filter(Boolean)
  if (parts.length === 0) return '?'
  return parts
    .map((part) => part[0])
    .slice(0, 2)
    .join('')
    .toUpperCase()
}

/** Lowercase, ASCII transliteration, hyphens – used for slugs and keys. */
export function slugify(value: string): string {
  return value
    .toLowerCase()
    .replace(/ä/g, 'ae')
    .replace(/ö/g, 'oe')
    .replace(/ü/g, 'ue')
    .replace(/ß/g, 'ss')
    .normalize('NFKD')
    .replace(/[\u0300-\u036f]/g, '')
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .replace(/-{2,}/g, '-')
}
