import { useAtomValue, useSetAtom } from 'jotai'
import { parseAsString, useQueryState } from 'nuqs'
import { useEffect } from 'react'
import { isInitialSourceForOperation } from './source-models'
import {
  autoLoadAfterSourcePageCountAtom,
  currentSourcesAtom,
  fetchNextSourcePageAtom,
  markSourcePollingTimedOutAtom,
  sourcesAwaitedOperationIdAtom,
  sourcesPollingPhaseAtom,
} from './state'

const INITIAL_SOURCE_POLL_TIMEOUT = 10 * 60 * 1000

export function SourcesRuntimeController() {
  const [awaitInitialSource, setAwaitInitialSource] = useQueryState(
    'awaitInitialSource',
    parseAsString,
  )
  const awaitedOperationId = awaitInitialSource?.trim()
  const currentSources = useAtomValue(currentSourcesAtom)
  const pollingPhase = useAtomValue(sourcesPollingPhaseAtom)
  const polledOperationId = useAtomValue(sourcesAwaitedOperationIdAtom)
  const autoLoadAfterPageCount = useAtomValue(autoLoadAfterSourcePageCountAtom)
  const fetchNextSourcePage = useSetAtom(fetchNextSourcePageAtom)
  const markPollingTimedOut = useSetAtom(markSourcePollingTimedOutAtom)

  useEffect(() => {
    if (
      awaitedOperationId &&
      currentSources.some((source) => isInitialSourceForOperation(source, awaitedOperationId))
    )
      void setAwaitInitialSource(null)
  }, [awaitedOperationId, currentSources, setAwaitInitialSource])

  useEffect(() => {
    if (pollingPhase !== 'awaiting' && pollingPhase !== 'initializing') return
    const timeout = globalThis.setTimeout(
      () => markPollingTimedOut(polledOperationId),
      INITIAL_SOURCE_POLL_TIMEOUT,
    )
    return () => globalThis.clearTimeout(timeout)
  }, [markPollingTimedOut, polledOperationId, pollingPhase])

  useEffect(() => {
    if (autoLoadAfterPageCount !== undefined) void fetchNextSourcePage()
  }, [autoLoadAfterPageCount, fetchNextSourcePage])

  return null
}
