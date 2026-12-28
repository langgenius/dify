import type { WorkflowGeneratorMode } from './types'
import { cn } from '@langgenius/dify-ui/cn'
import { SkeletonText } from '@langgenius/dify-ui/skeleton'
import { queryOptions, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'

type Props = {
  mode: WorkflowGeneratorMode
  onSelect: (prompt: string) => void
}

const SKELETON_WIDTHS = ['w-24', 'w-50', 'w-78', 'w-51']

/**
 * "Ideas for you" chips under the instruction textarea.
 *
 * Primary content is AI-generated, workspace-grounded suggestions fetched when
 * the modal opens (cached per mode and language for the current page session);
 * a ↻ refresh pulls a fresh set. When the backend can't generate (no default
 * model, quota, parse failure) it returns an empty list and we silently fall
 * back to a curated static list, so the row is never empty. Create-only — the
 * parent hides it in refine mode.
 */
const ExamplePrompts = ({ mode, onSelect }: Props) => {
  const { t, i18n } = useTranslation(['common', 'workflowGenerator'])

  const staticPrompts =
    mode === 'workflow'
      ? [
          t(($) => $['workflowGenerator.examples.workflow.summarize'], {
            ns: 'workflowGenerator',
          }),
          t(($) => $['workflowGenerator.examples.workflow.translate'], {
            ns: 'workflowGenerator',
          }),
          t(($) => $['workflowGenerator.examples.workflow.rag'], { ns: 'workflowGenerator' }),
          t(($) => $['workflowGenerator.examples.workflow.classify'], { ns: 'workflowGenerator' }),
        ]
      : [
          t(($) => $['workflowGenerator.examples.chatflow.support'], { ns: 'workflowGenerator' }),
          t(($) => $['workflowGenerator.examples.chatflow.tutor'], { ns: 'workflowGenerator' }),
          t(($) => $['workflowGenerator.examples.chatflow.triage'], { ns: 'workflowGenerator' }),
        ]

  const suggestionsQueryOptions = consoleQuery.workflowGenerate.suggestions.post.queryOptions({
    input: { body: { mode, language: i18n.language, count: 4 } },
    staleTime: Infinity,
    gcTime: Infinity,
    refetchOnMount: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
    retry: false,
    meta: { errorToast: false },
  })

  const { data, isFetching, refetch } = useQuery(
    queryOptions({
      ...suggestionsQueryOptions,
      queryFn: async (context) => {
        const res = await suggestionsQueryOptions.queryFn(context)
        const suggestions = res.suggestions.map((s) => s.trim()).filter(Boolean)
        if (!suggestions.length) throw new Error('Empty suggestions')
        return { suggestions }
      },
    }),
  )

  const prompts = data?.suggestions ?? staticPrompts

  return (
    <div className="mt-3">
      <div className="mb-1.5 flex items-center gap-1">
        <span className="system-xs-medium-uppercase text-text-tertiary">
          {t(($) => $['workflowGenerator.examples.label'], { ns: 'workflowGenerator' })}
        </span>
        <button
          type="button"
          aria-label={t(($) => $['workflowGenerator.examples.refresh'], {
            ns: 'workflowGenerator',
          })}
          title={t(($) => $['workflowGenerator.examples.refresh'], { ns: 'workflowGenerator' })}
          className="flex size-4 items-center justify-center rounded text-text-quaternary outline-hidden hover:text-text-tertiary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid disabled:cursor-not-allowed disabled:opacity-50"
          onClick={() => {
            void refetch()
          }}
          disabled={isFetching}
        >
          <span
            aria-hidden="true"
            className={cn('i-ri-refresh-line size-3.5', isFetching && 'animate-spin')}
          />
        </button>
      </div>
      {isFetching ? (
        <div
          role="status"
          aria-label={t(($) => $.loading, { ns: 'common' })}
          className="flex flex-wrap gap-1.5"
        >
          {SKELETON_WIDTHS.map((width) => (
            <div
              key={width}
              className="rounded-md border-[0.5px] border-divider-regular bg-components-button-secondary-bg px-2 py-1"
            >
              <SkeletonText className={cn('system-xs-regular', width)} />
            </div>
          ))}
        </div>
      ) : (
        <div className="flex flex-wrap gap-1.5">
          {prompts.map((prompt) => (
            <button
              key={prompt}
              type="button"
              className="rounded-md border-[0.5px] border-divider-regular bg-components-button-secondary-bg px-2 py-1 system-xs-regular text-text-secondary outline-hidden hover:bg-components-button-secondary-bg-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
              onClick={() => onSelect(prompt)}
            >
              {prompt}
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

export default ExamplePrompts
