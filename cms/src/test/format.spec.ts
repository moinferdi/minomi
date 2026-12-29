import { describe, expect, it } from 'vitest'

import { formatDate, formatDateTime, initials, slugify } from '@/utils/format'

describe('format helpers', () => {
  it('formats dates', () => {
    expect(formatDate('2026-12-29')).toBe('29.12.2026')
    expect(formatDate(null)).toBe('—')
    expect(formatDate(undefined)).toBe('—')
    expect(formatDate('not-a-date')).toBe('—')
    expect(formatDate('')).toBe('—')
  })

  it('formats date-time values', () => {
    const formatted = formatDateTime('2026-12-29T14:05:00Z')
    expect(formatted).toMatch(/29\.12\.2026/)
    expect(formatDateTime(null)).toBe('—')
    expect(formatDateTime('nope')).toBe('—')
  })

  it('derives initials', () => {
    expect(initials('Max Mustermann')).toBe('MM')
    expect(initials('Anna')).toBe('A')
    expect(initials('  ')).toBe('?')
    expect(initials(null)).toBe('?')
  })

  it('slugifies German text', () => {
    expect(slugify('Über uns & Größe')).toBe('ueber-uns-groesse')
    expect(slugify('  Café  au Lait! ')).toBe('cafe-au-lait')
    expect(slugify('a---b')).toBe('a-b')
    expect(slugify('---')).toBe('')
  })
})
