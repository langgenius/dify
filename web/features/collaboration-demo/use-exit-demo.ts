import { useQueryStates } from 'nuqs'
import { useNavigate } from 'react-router'
import { flushEvents } from '@/app/components/base/amplitude/utils'
import { demoSearchParams } from './query-params'

function openedFromSameOrigin() {
  try {
    return window.opener?.location.origin === window.location.origin
  } catch {
    return false
  }
}

function sendQueuedEvents() {
  return Promise.race([
    flushEvents()?.promise,
    new Promise((resolve) => window.setTimeout(resolve, 500)),
  ]).catch(() => {})
}

export function useExitDemo() {
  const navigate = useNavigate()
  const [{ source }] = useQueryStates(demoSearchParams)
  return () => {
    if (!openedFromSameOrigin() && source !== 'notification') {
      void navigate('/apps', { replace: true })
      return
    }
    void sendQueuedEvents().then(() => {
      window.close()
      if (!window.closed) void navigate('/apps', { replace: true })
    })
  }
}
