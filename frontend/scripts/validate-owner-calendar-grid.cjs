const assert = require('node:assert/strict')
const { calendarWeeks } = require('../src/features/scheduling/calendar.ts')
for (let year = 2024; year <= 2028; year++) {
  for (let month = 1; month <= 12; month++) {
    const weeks = calendarWeeks(year, month)
    assert.ok(weeks.every(week => week.length === 7))
    const cells = weeks.flat()
    const count = new Date(Date.UTC(year, month, 0)).getUTCDate()
    assert.equal(cells.indexOf(1), new Date(Date.UTC(year, month - 1, 1)).getUTCDay())
    assert.deepEqual(cells.filter(day => day !== null), Array.from({ length: count }, (_, i) => i + 1))
  }
}
assert.equal(calendarWeeks(2024, 2).flat().includes(29), true)
assert.equal(calendarWeeks(2026, 2).flat().includes(29), false)
assert.deepEqual(calendarWeeks(2026, 12)[0], [null, null, 1, 2, 3, 4, 5])
console.log('owner calendar grid: passed')
