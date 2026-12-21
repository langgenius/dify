'use client'

import type { UsageFilters } from './usage-list'
import { useState } from 'react'
import { days } from './fixtures'
import { UsageChart } from './usage-chart'
import { UsageList } from './usage-list'

export default function TriggerDetails() {
  const [range, setRange] = useState(7)
  const [filters, setFilters] = useState<UsageFilters>({})
  const { day, source } = filters
  const dates = days.slice(-range)

  return (
    <>
      <UsageChart
        dates={dates}
        day={day}
        source={source}
        onRange={(size) => {
          setRange(size)
          setFilters({ ...filters, day: undefined })
        }}
        onDay={(value) => setFilters({ ...filters, day: value })}
        onSource={(value) => setFilters({ day, source: value })}
      />
      <UsageList dates={day ? [day] : dates} filters={filters} onFilter={setFilters} />
    </>
  )
}
