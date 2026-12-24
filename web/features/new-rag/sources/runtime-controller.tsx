import { useAtomValue, useSetAtom } from 'jotai'
import { parseAsString, useQueryState } from 'nuqs'
import { useEffect } from 'react'
import { isInitialSourceForOperation } from './source-models'
import {
  currentSourcesAtom,
  fetchNextSourcePageAtom,
  loadedSourcePageCountAtom,
  markSourcePollingTimedOutAtom,
  shouldAutoLoadNextSourcePageAtom,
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
  const shouldAutoLoadNextSourcePage = useAtomValue(shouldAutoLoadNextSourcePageAtom)
  const loadedSourcePageCount = useAtomValue(loadedSourcePageCountAtom)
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
    const timeout = globalThis.setTimeout(markPollingTimedOut, INITIAL_SOURCE_POLL_TIMEOUT)
    return () => globalThis.clearTimeout(timeout)
  }, [awaitedOperationId, markPollingTimedOut, pollingPhase])

  // Re-evaluate after every loaded page: a fast response can complete within one render, so the
  // auto-load condition may stay true without ever flipping while the page is fetched.
  useEffect(() => {
    if (shouldAutoLoadNextSourcePage) void fetchNextSourcePage()
  }, [fetchNextSourcePage, loadedSourcePageCount, shouldAutoLoadNextSourcePage])

  return null
}
