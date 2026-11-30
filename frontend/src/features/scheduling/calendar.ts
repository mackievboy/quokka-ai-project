export interface CalendarMonth {
  year: number
  month: number
}

export function daysInCalendarMonth(year: number, month: number) {
  if (!Number.isInteger(year) || !Number.isInteger(month) || month < 1 || month > 12) return 0
  return new Date(Date.UTC(year, month, 0)).getUTCDate()
}

export function isValidCalendarDate(year: number, month: number, day: number) {
  return Number.isInteger(day) && day >= 1 && day <= daysInCalendarMonth(year, month)
}

export function clampCalendarDay(year: number, month: number, day: number) {
  const lastDay = daysInCalendarMonth(year, month)
  if (lastDay === 0) return 1
  return Math.min(Math.max(1, day), lastDay)
}

export function moveCalendarMonth(year: number, month: number, offset: number): CalendarMonth {
  const absoluteMonth = year * 12 + (month - 1) + offset
  const nextYear = Math.floor(absoluteMonth / 12)
  const nextMonth = ((absoluteMonth % 12) + 12) % 12 + 1
  return { year: nextYear, month: nextMonth }
}
