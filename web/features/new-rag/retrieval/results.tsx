import type { AnchorHTMLAttributes, ComponentProps, PropsWithChildren, ReactNode } from 'react'
import type { RetrievalEvidence } from './model'
import type { MarkdownProps } from '@/app/components/base/markdown'
import { Button, buttonVariants } from '@langgenius/dify-ui/button'
import { cn } from '@langgenius/dify-ui/cn'
import { Menu, MenuContent, MenuItem, MenuTrigger } from '@langgenius/dify-ui/menu'
import { Skeleton, SkeletonText } from '@langgenius/dify-ui/skeleton'
import { useAtomValueRawSync } from 'jotai'
import { createContext, use, useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Link, useNavigate } from 'react-router'
import { Markdown } from '@/app/components/base/markdown'
import MarkdownLink from '@/app/components/base/markdown-blocks/link'
import ThinkBlock from '@/app/components/base/markdown-blocks/think-block'
import { TextLink } from '@/app/components/base/text-link'
import DocumentFileIcon from '@/app/components/datasets/common/document-file-icon'
import { toast } from '@/app/notifications'
import { resolveLogicalDocumentCitation } from '@/service/knowledge-fs/document-citation'
import { getErrorMessage } from '@/utils/error-message'
import { runWithCleanup } from '@/utils/run-with-cleanup'
import { newKnowledgeDocumentDetailPath } from '../routes'
import { retrievalKnowledgeSpaceIdAtom } from './state/inputs'

export type QualityDecision = 'bad-case' | 'golden'
export type BadCaseReason = 'low-score' | 'retrieval-miss'

function ScorePill({ score }: { score: number }) {
  const { i18n, t } = useTranslation(['dataset', 'knowledgeRetrieval'])
  const normalized = Math.max(0, Math.min(1, score))
  const numberFormat = new Intl.NumberFormat(i18n.language, {
    maximumFractionDigits: 2,
    minimumFractionDigits: 2,
  })
  const displayedScore = `${normalized > 0 && normalized < 0.01 ? '<' : ''}${numberFormat.format(
    normalized > 0 && normalized < 0.01 ? 0.01 : normalized,
  )}`
  return (
    <span className="relative inline-flex h-5 min-w-5 shrink-0 items-center justify-center gap-0.75 overflow-hidden rounded-md border border-components-progress-bar-border bg-util-colors-blue-brand-blue-brand-50 px-1.25 text-util-colors-blue-brand-blue-brand-700">
      <span
        aria-hidden
        className="absolute inset-y-0 inset-s-0 border-e-[1.5px] border-components-progress-bar-progress-highlight bg-util-colors-blue-brand-blue-brand-100"
        style={{ width: `${normalized * 100}%` }}
      />
      <span className="relative system-2xs-medium">
        {t(($) => $['retrievalTest.score'], { ns: 'knowledgeRetrieval' })}
      </span>
      <span className="relative system-xs-semibold">{displayedScore}</span>
    </span>
  )
}

function EvidenceOpenAction({ evidence }: { evidence: RetrievalEvidence }) {
  const { t } = useTranslation(['knowledgeCitation', 'dataset', 'knowledgeRetrieval'])
  const navigate = useNavigate()
  const knowledgeSpaceId = useAtomValueRawSync(retrievalKnowledgeSpaceIdAtom)
  const [isResolving, setIsResolving] = useState(false)
  if (evidence.availability === 'unavailable') return null
  const actionClassName =
    'flex shrink-0 items-center gap-1 rounded-md px-1.5 py-1 system-xs-medium text-text-tertiary outline-hidden hover:bg-state-base-hover hover:text-text-secondary focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-solid focus-visible:outline-state-accent-solid disabled:cursor-wait disabled:opacity-60'
  const openHref = evidence.documentId
    ? newKnowledgeDocumentDetailPath(knowledgeSpaceId, evidence.documentId, {
        chunkId: evidence.chunkId,
        revision: evidence.documentRevision,
      })
    : undefined

  if (openHref) {
    return (
      <Link to={openHref} className={actionClassName}>
        {t(($) => $['retrievalTest.open'], { ns: 'knowledgeRetrieval' })}
        <span aria-hidden className="i-ri-arrow-right-up-line size-3.5" />
      </Link>
    )
  }

  const documentAssetId = evidence.documentAssetId
  if (!documentAssetId) return null

  const handleOpen = async () => {
    setIsResolving(true)
    return await runWithCleanup(
      async () => {
        try {
          const citation = await resolveLogicalDocumentCitation({
            documentAssetId,
            documentVersion: evidence.documentVersion,
            knowledgeSpaceId,
          })
          if (!citation) {
            toast.error(t(($) => $.documentNotFoundDescription, { ns: 'knowledgeCitation' }))
            return
          }
          void navigate(
            newKnowledgeDocumentDetailPath(knowledgeSpaceId, citation.documentId, {
              chunkId: evidence.chunkId,
              revision: citation.revision,
            }),
          )
        } catch (error) {
          toast.error(
            getErrorMessage(error) ??
              t(($) => $.documentLoadErrorDescription, { ns: 'knowledgeCitation' }),
          )
        }
      },
      () => {
        setIsResolving(false)
      },
    )
  }

  return (
    <button
      type="button"
      className={actionClassName}
      disabled={isResolving}
      aria-busy={isResolving}
      onClick={handleOpen}
    >
      {t(($) => $['retrievalTest.open'], { ns: 'knowledgeRetrieval' })}
      <span
        aria-hidden
        className={cn(
          'size-3.5',
          isResolving ? 'i-ri-loader-2-line animate-spin' : 'i-ri-arrow-right-up-line',
        )}
      />
    </button>
  )
}

function EvidenceCardLayout({
  body,
  className,
  footer,
  header,
  ...props
}: Omit<ComponentProps<'article'>, 'children'> & {
  body: ReactNode
  footer: ReactNode
  header: ReactNode
}) {
  return (
    <article
      className={cn('overflow-hidden rounded-xl bg-components-panel-bg outline-hidden', className)}
      {...props}
    >
      <div className="flex flex-col gap-1 px-3 pt-3 pb-2">
        <div className="flex items-center gap-2">{header}</div>
        {body}
      </div>
      {!!footer && (
        <footer className="flex h-10 items-center gap-1.5 border-t border-divider-subtle py-2 ps-3 pe-2">
          {footer}
        </footer>
      )}
    </article>
  )
}

export function EvidenceCardSkeleton() {
  return (
    <EvidenceCardLayout
      aria-hidden="true"
      header={
        <>
          <div className="min-w-0 flex-1">
            <SkeletonText className="w-30 system-xs-medium" />
          </div>
          <Skeleton className="h-5 w-16 rounded-md" />
        </>
      }
      body={
        <div>
          <SkeletonText className="w-full body-md-regular" />
          <SkeletonText className="w-full body-md-regular" />
          <SkeletonText className="w-3/5 body-md-regular" />
        </div>
      }
      footer={
        <>
          <Skeleton className="size-4 rounded-sm" />
          <SkeletonText className="w-50 system-sm-regular" />
          <span className="min-w-0 flex-1" />
          <SkeletonText className="w-10 system-xs-medium" />
        </>
      }
    />
  )
}

export function ResultSkeleton() {
  const { t } = useTranslation(['common'])

  return (
    <div role="status" aria-label={t(($) => $.loading, { ns: 'common' })} className="space-y-3">
      <EvidenceCardSkeleton />
      <EvidenceCardSkeleton />
      <EvidenceCardSkeleton />
    </div>
  )
}

export function EvidenceCard({
  citationTargetId,
  citationTargeted,
  evidence,
  index,
}: {
  citationTargetId?: string
  citationTargeted?: boolean
  evidence: RetrievalEvidence
  index: number
}) {
  const { t } = useTranslation(['dataset', 'knowledgeRetrieval', 'knowledgeSpace'])
  const unavailable = evidence.availability === 'unavailable'

  return (
    <EvidenceCardLayout
      id={citationTargetId}
      tabIndex={citationTargetId ? -1 : undefined}
      className={citationTargeted ? 'ring-2 ring-state-accent-solid ring-inset' : undefined}
      header={
        <>
          <h3 className="flex min-w-0 flex-1 items-center gap-0.5 truncate system-xs-medium text-text-tertiary">
            <span aria-hidden className="i-custom-public-knowledge-selection-mod size-3 shrink-0" />
            <span className="truncate">
              {unavailable
                ? `${t(($) => $['qualityPage.evidence'], { ns: 'knowledgeSpace' })} ${index + 1} · ${t(($) => $['cornerLabel.unavailable'], { ns: 'dataset' })}`
                : evidence.title || `Chunk ${index + 1}`}
            </span>
          </h3>
          {!unavailable && evidence.score !== undefined && <ScorePill score={evidence.score} />}
        </>
      }
      body={
        <>
          {unavailable ? (
            <div className="flex items-start gap-2 rounded-lg bg-state-base-hover px-3 py-2 text-text-tertiary">
              <span aria-hidden className="mt-0.5 i-ri-error-warning-line size-4 shrink-0" />
              <p className="body-sm-regular">
                {t(($) => $['qualityPage.evaluation.evidenceUnavailable'], {
                  ns: 'knowledgeSpace',
                })}
              </p>
            </div>
          ) : (
            <p className="body-md-regular tracking-[-0.07px] whitespace-pre-wrap text-text-secondary">
              {evidence.text}
            </p>
          )}
          {!unavailable && evidence.images.length > 0 && (
            <div className="flex gap-1 overflow-hidden py-1">
              {evidence.images.slice(0, 4).map((image) => (
                <span
                  key={image}
                  className="flex size-8 shrink-0 items-center justify-center p-0.5"
                >
                  <img
                    src={image}
                    alt=""
                    className="size-7.5 border-2 border-effects-image-frame object-cover shadow-xs"
                  />
                </span>
              ))}
              {evidence.images.length > 4 && (
                <span className="flex h-8 shrink-0 items-center px-0.5 py-1">
                  <span className="flex size-7 items-center justify-center rounded-sm border-[1.5px] border-components-panel-bg bg-divider-regular system-xs-regular text-text-tertiary">
                    +{evidence.images.length - 4}
                  </span>
                </span>
              )}
            </div>
          )}
        </>
      }
      footer={
        !unavailable && (
          <>
            <span aria-hidden className="flex size-4 shrink-0 items-center justify-center">
              <DocumentFileIcon name={evidence.documentName ?? evidence.title} size="sm" />
            </span>
            <span className="min-w-0 truncate system-sm-regular text-text-secondary">
              {evidence.documentName ?? evidence.title}
            </span>
            {evidence.revision && (
              <span className="shrink-0 rounded-xs bg-divider-subtle px-1.25 py-px system-xs-regular text-text-tertiary">
                {t(($) => $['retrievalTest.revision'], {
                  ns: 'knowledgeRetrieval',
                  revision: evidence.revision,
                })}
              </span>
            )}
            {evidence.page !== undefined && (
              <span className="shrink-0 system-xs-regular text-text-tertiary">
                {t(($) => $['retrievalTest.page'], {
                  ns: 'knowledgeRetrieval',
                  page: evidence.page,
                })}
              </span>
            )}
            <span className="min-w-0 flex-1" />
            <EvidenceOpenAction evidence={evidence} />
          </>
        )
      }
    />
  )
}

export function EmptyState({
  description,
  kind = 'initial',
  title,
}: {
  description: string
  kind?: 'initial' | 'no-results'
  title: string
}) {
  return (
    <div className="flex min-h-full flex-col items-center justify-center px-8 text-center">
      <span
        aria-hidden
        className={cn(
          kind === 'initial'
            ? 'i-custom-vender-main-nav-quick-search size-6 text-text-tertiary'
            : 'i-ri-alert-fill size-5 text-text-warning',
        )}
      />
      <h2 className="mt-1.5 system-md-medium text-text-primary">{title}</h2>
      <p className="mt-1.5 max-w-97.25 system-xs-regular text-text-tertiary">{description}</p>
    </div>
  )
}

export function FailedResult({
  description,
  onRetry,
  pending = false,
  recovery,
}: {
  description: ReactNode
  onRetry?: () => void
  pending?: boolean
  recovery?: { href: string; label: string }
}) {
  const { t } = useTranslation(['dataset', 'knowledgeRetrieval'])
  return (
    <div
      role="alert"
      className="mt-3 flex min-h-10 items-start gap-1.5 rounded-[10px] bg-util-colors-red-red-500/5 px-3 py-2"
    >
      <span
        aria-hidden
        className="mt-0.75 i-ri-alert-fill size-3.5 shrink-0 text-text-destructive"
      />
      <p className="min-w-0 flex-1 system-sm-regular wrap-break-word text-text-secondary">
        {t(($) => $['retrievalTest.failedTitle'], { ns: 'knowledgeRetrieval' })}
        {' — '}
        <span>{description}</span>
      </p>
      {recovery ? (
        <Link
          to={recovery.href}
          className={cn(buttonVariants({ size: 'sm', variant: 'secondary' }), 'shrink-0')}
        >
          {recovery.label}
        </Link>
      ) : onRetry ? (
        <Button
          size="sm"
          variant="secondary"
          className="shrink-0"
          loading={pending}
          onClick={onRetry}
        >
          {t(($) => $['retrievalTest.retry'], { ns: 'knowledgeRetrieval' })}
        </Button>
      ) : null}
    </div>
  )
}

const researchCitationPattern = /(?<!\\)\[(\d+)\](?!\s*(?:\(|:))/g
const researchCodePattern = /(```[\s\S]*?(?:```|$)|~~~[\s\S]*?(?:~~~|$)|`[^`\n]*(?:`|$))/g

function linkResearchCitations(answer: string, citationCount: number) {
  return answer
    .split(researchCodePattern)
    .map((segment, index) => {
      if (index % 2 === 1) return segment
      return segment.replace(researchCitationPattern, (citation, rawCitationNumber: string) => {
        const citationNumber = Number(rawCitationNumber)
        if (citationNumber < 1 || citationNumber > citationCount) return citation
        return `[${citation}](#research-evidence-${citationNumber})`
      })
    })
    .join('')
}

type ResearchAnswerLinkProps = PropsWithChildren<AnchorHTMLAttributes<HTMLAnchorElement>> & {
  node?: unknown
  onCitationClick: (citationIndex: number) => void
}

function ResearchAnswerLink({
  children,
  href,
  node,
  onCitationClick,
  ...props
}: ResearchAnswerLinkProps) {
  const citationMatch = href?.match(/^#research-evidence-(\d+)$/)
  if (!citationMatch)
    return (
      <MarkdownLink {...props} href={href} node={node}>
        {children}
      </MarkdownLink>
    )

  const citationIndex = Number(citationMatch[1]) - 1
  return (
    <button
      type="button"
      className="rounded-sm px-0.5 font-medium text-text-accent outline-hidden hover:bg-state-accent-hover focus-visible:outline-2 focus-visible:outline-offset-0 focus-visible:outline-state-accent-solid focus-visible:outline-solid"
      onClick={() => onCitationClick(citationIndex)}
    >
      {children}
    </button>
  )
}

const ResearchAnswerStateContext = createContext<'active' | 'complete'>('complete')

function ResearchAnswerDetails({
  node: _node,
  ...props
}: ComponentProps<typeof ThinkBlock> & { node?: unknown }) {
  const responseState = use(ResearchAnswerStateContext)
  return <ThinkBlock {...props} responseState={responseState} />
}

export function ResearchAnswer({
  answer,
  citationCount,
  onCitationClick,
  researchTaskId,
  streaming,
}: {
  answer: string
  citationCount: number
  onCitationClick: (citationIndex: number) => void
  researchTaskId: string
  streaming: boolean
}) {
  const { t } = useTranslation(['dataset', 'knowledgeRetrieval'])
  const linkedAnswer = useMemo(
    () => linkResearchCitations(answer, citationCount),
    [answer, citationCount],
  )
  const citationComponents = useMemo<NonNullable<MarkdownProps['customComponents']>>(
    () => ({
      a: (props) => <ResearchAnswerLink {...props} onCitationClick={onCitationClick} />,
      details: ResearchAnswerDetails,
    }),
    [onCitationClick],
  )
  return (
    <section className="mt-3 rounded-xl border border-components-panel-border bg-components-panel-bg px-4 py-3.5 shadow-xs">
      <header className="mb-3 flex items-center gap-2">
        <span aria-hidden className="i-ri-sparkling-2-fill size-4 text-text-accent" />
        <h3 className="system-sm-semibold text-text-primary">
          {t(
            ($) =>
              streaming ? $['retrievalTest.generatingActive'] : $['retrievalTest.generating'],
            { ns: 'knowledgeRetrieval' },
          )}
        </h3>
        {streaming && (
          <span
            aria-hidden
            // oxlint-disable-next-line dify/no-handwritten-skeleton -- Marks an answer that is still being written.
            className="size-1.5 animate-pulse rounded-full bg-text-accent motion-reduce:animate-none"
          />
        )}
      </header>
      <div aria-live="polite" aria-atomic="false">
        <ResearchAnswerStateContext key={researchTaskId} value={streaming ? 'active' : 'complete'}>
          <Markdown
            className="text-[13px]! leading-5.5! wrap-break-word text-text-secondary!"
            content={linkedAnswer}
            customComponents={citationComponents}
            isAnimating={streaming}
            mode={streaming ? 'streaming' : undefined}
          />
        </ResearchAnswerStateContext>
      </div>
    </section>
  )
}

export function QualityActions({
  badCaseAvailable,
  decision,
  noResults,
  onBadCase,
  onGolden,
  pending,
  qualityHref,
}: {
  badCaseAvailable: boolean
  decision?: QualityDecision
  noResults?: boolean
  onBadCase: (reason: BadCaseReason) => Promise<void>
  onGolden: () => void
  pending?: boolean
  qualityHref: string
}) {
  const { t } = useTranslation(['dataset', 'knowledgeRetrieval', 'knowledgeSpace'])
  if (decision) {
    return (
      <div
        aria-live="polite"
        className="flex min-h-14 items-center justify-between gap-3 border-t border-divider-subtle px-5"
      >
        <span className="flex items-center gap-2 system-sm-medium text-text-success">
          <span aria-hidden className="i-ri-checkbox-circle-fill size-4" />
          {t(
            ($) =>
              decision === 'golden'
                ? $['retrievalTest.savedGoldenQuestion']
                : $['retrievalTest.savedBadCase'],
            { ns: 'knowledgeRetrieval' },
          )}
        </span>
        <TextLink render={<Link to={qualityHref} />} className="px-1 py-0.5 system-sm-semibold">
          {t(($) => $['retrievalTest.viewInQuality'], { ns: 'knowledgeRetrieval' })}
        </TextLink>
      </div>
    )
  }
  if (!badCaseAvailable && noResults) return null

  return (
    <div className="flex shrink-0 items-center justify-end gap-3 border-t border-divider-regular pt-4 pb-1">
      {badCaseAvailable && (
        <Menu>
          <MenuTrigger
            render={<Button loading={pending} variant={noResults ? 'secondary' : 'ghost'} />}
          >
            <span aria-hidden className="i-ri-thumb-down-line size-4" />
            {t(($) => $['retrievalTest.makeBadCase'], { ns: 'knowledgeRetrieval' })}
          </MenuTrigger>
          <MenuContent side="top" className="w-44">
            <MenuItem onClick={() => void onBadCase('low-score')}>
              {t(($) => $['qualityPage.reasonValues.lowScore'], { ns: 'knowledgeSpace' })}
            </MenuItem>
            <MenuItem onClick={() => void onBadCase('retrieval-miss')}>
              {t(($) => $['qualityPage.reasonValues.retrievalMiss'], { ns: 'knowledgeSpace' })}
            </MenuItem>
          </MenuContent>
        </Menu>
      )}
      {!noResults && (
        <Button loading={pending} variant="secondary" onClick={onGolden}>
          <span aria-hidden className="i-ri-thumb-up-line size-4" />
          {t(($) => $['retrievalTest.keepGoldenQuestion'], { ns: 'knowledgeRetrieval' })}
        </Button>
      )}
    </div>
  )
}
