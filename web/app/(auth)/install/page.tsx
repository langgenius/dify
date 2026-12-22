import { useSuspenseQuery } from '@tanstack/react-query'
import { Navigate } from 'react-router'
import { consoleQuery } from '@/service/console'
import InstallForm from './installForm'

export default function Install() {
  // Setup finishes outside this query, so every visit has to read the current step.
  const { data: setup } = useSuspenseQuery(
    consoleQuery.setup.get.queryOptions({ staleTime: 0, refetchOnWindowFocus: false }),
  )

  if (setup.step === 'finished') return <Navigate to="/signin" replace />

  return <InstallForm />
}
