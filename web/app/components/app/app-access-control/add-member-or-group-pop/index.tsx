'use client'

import type { Subject as ApiSubject } from '@dify/contracts/enterprise/types.gen'
import type { InfiniteData } from '@tanstack/react-query'
import type { AccessControlSubjects } from '../specific-groups-or-members'
import type {
  AccessControlGroup,
  Subject,
  SubjectAccount,
  SubjectGroup,
} from '@/models/access-control'
import { Button } from '@langgenius/dify-ui/button'
import { Popover, PopoverContent, PopoverTitle, PopoverTrigger } from '@langgenius/dify-ui/popover'
import {
  ScrollArea,
  ScrollAreaContent,
  ScrollAreaScrollbar,
  ScrollAreaThumb,
  ScrollAreaViewport,
} from '@langgenius/dify-ui/scroll-area'
import { SpinnerIcon } from '@langgenius/dify-ui/spinner'
import { useInfiniteQuery } from '@tanstack/react-query'
import { useDebouncedValue } from 'foxact/use-debounced-value'
import { useEffect, useRef, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { SubjectType } from '@/models/access-control'
import { consoleQuery } from '@/service/console'
import { toAccessControlAccount } from '../whitelist-subjects'
import { SelectedGroupsBreadcrumb } from './breadcrumb'
import { SubjectItem } from './subject-item'

function selectCandidate(subject: ApiSubject): Subject[] {
  if (!subject.subjectId) return []
  if (subject.subjectType === SubjectType.GROUP) {
    const group = subject.groupData
    if (!group?.id || !group.name) return []
    return [
      {
        subjectId: subject.subjectId,
        subjectType: SubjectType.GROUP,
        groupData: { id: group.id, name: group.name, groupSize: group.groupSize ?? 0 },
      },
    ]
  }
  if (subject.subjectType === SubjectType.ACCOUNT) {
    const accountData = toAccessControlAccount(subject.accountData)
    if (!accountData) return []
    return [{ subjectId: subject.subjectId, subjectType: SubjectType.ACCOUNT, accountData }]
  }
  return []
}

function selectCandidatePages<TPage extends { subjects?: ApiSubject[] }>(
  data: InfiniteData<TPage, number>,
) {
  return {
    ...data,
    pages: data.pages.map((page) => ({
      ...page,
      subjects: (page.subjects ?? []).flatMap(selectCandidate),
    })),
  }
}

type AddMemberOrGroupDialogProps = {
  subjects: AccessControlSubjects
  onChange: (subjects: AccessControlSubjects) => void
}

export default function AddMemberOrGroupDialog({
  subjects: selectedAccessSubjects,
  onChange,
}: AddMemberOrGroupDialogProps) {
  const { t } = useTranslation(['app', 'common'])
  const [open, setOpen] = useState(false)
  const [keyword, setKeyword] = useState('')
  const [selectedGroupsForBreadcrumb, setSelectedGroupsForBreadcrumb] = useState<
    AccessControlGroup[]
  >([])
  const scrollRootRef = useRef<HTMLDivElement>(null)
  const anchorRef = useRef<HTMLDivElement>(null)
  const debouncedKeyword = useDebouncedValue(keyword, 500)
  const lastAvailableGroup = selectedGroupsForBreadcrumb[selectedGroupsForBreadcrumb.length - 1]
  const { isLoading, isFetchingNextPage, fetchNextPage, data } = useInfiniteQuery(
    consoleQuery.enterprise.webAppAuth.searchForWhilteListCandidates.infiniteOptions({
      input: (pageNumber: number) => ({
        query: {
          keyword: debouncedKeyword || undefined,
          groupId: lastAvailableGroup?.id,
          resultsPerPage: 10,
          pageNumber,
        },
      }),
      initialPageParam: 1,
      getNextPageParam: (lastPage, _pages, lastPageParam) =>
        lastPage.hasMore ? (lastPage.currPage ?? lastPageParam) + 1 : undefined,
      select: selectCandidatePages,
      enabled: open,
    }),
  )
  const pages = data?.pages ?? []
  const candidates = pages.flatMap((page) => page.subjects)
  const hasResults = pages.length > 0 && candidates.length > 0
  const shouldShowBreadcrumb = hasResults || selectedGroupsForBreadcrumb.length > 0
  const hasMore = pages[pages.length - 1]?.hasMore ?? false
  const searchLabel = t(($) => $['accessControlDialog.operateGroupAndMember.searchPlaceholder'], {
    ns: 'app',
  })
  const noResultLabel = t(($) => $['accessControlDialog.operateGroupAndMember.noResult'], {
    ns: 'app',
  })

  useEffect(() => {
    let observer: IntersectionObserver | undefined
    if (anchorRef.current) {
      observer = new IntersectionObserver(
        (entries) => {
          if (entries[0]!.isIntersecting && !isLoading && hasMore) void fetchNextPage()
        },
        { root: scrollRootRef.current, rootMargin: '20px' },
      )
      observer.observe(anchorRef.current)
    }
    return () => observer?.disconnect()
  }, [isLoading, fetchNextPage, hasMore])

  const handleOpenChange = (nextOpen: boolean) => {
    if (!nextOpen) {
      setKeyword('')
      setSelectedGroupsForBreadcrumb([])
    }
    setOpen(nextOpen)
  }

  const handleSubjectToggle = (subject: Subject) => {
    const { groups, members } = selectedAccessSubjects

    if (subject.subjectType === SubjectType.GROUP) {
      const group = (subject as SubjectGroup).groupData
      const selected = groups.some((candidate) => candidate.id === group.id)
      onChange({
        groups: selected
          ? groups.filter((candidate) => candidate.id !== group.id)
          : [...groups, group],
        members,
      })
      return
    }

    const member = (subject as SubjectAccount).accountData
    const selected = members.some((candidate) => candidate.id === member.id)
    onChange({
      groups,
      members: selected
        ? members.filter((candidate) => candidate.id !== member.id)
        : [...members, member],
    })
  }

  const isSubjectSelected = (subject: Subject) =>
    subject.subjectType === SubjectType.GROUP
      ? selectedAccessSubjects.groups.some((group) => group.id === subject.subjectId)
      : selectedAccessSubjects.members.some((member) => member.id === subject.subjectId)

  const statusText = hasResults ? null : noResultLabel

  return (
    <Popover open={open} onOpenChange={handleOpenChange}>
      <PopoverTrigger
        render={
          <Button
            variant="ghost-accent"
            size="small"
            aria-label={t(($) => $['operation.add'], { ns: 'common' })}
            className="min-w-13 shrink-0 gap-x-0.5 px-2 data-popup-open:bg-state-accent-hover"
          >
            <span className="i-ri-add-circle-fill size-4 shrink-0" aria-hidden="true" />
            <span className="shrink-0">{t(($) => $['operation.add'], { ns: 'common' })}</span>
          </Button>
        }
      />
      <PopoverContent
        align="end"
        alignOffset={300}
        className="relative w-100 overflow-hidden bg-components-panel-bg-blur p-0 backdrop-blur-[5px]"
        onClick={(event) => event.stopPropagation()}
      >
        <PopoverTitle className="sr-only">{searchLabel}</PopoverTitle>
        <ScrollArea className="max-h-100 overflow-hidden">
          <ScrollAreaViewport
            ref={scrollRootRef}
            role="region"
            aria-label={searchLabel}
            className="max-h-100 overscroll-contain"
            style={{ overflowX: 'hidden' }}
          >
            <ScrollAreaContent style={{ minWidth: 0 }}>
              <div className="sticky top-0 z-10 bg-components-panel-bg-blur p-2 pb-0.5 backdrop-blur-[5px]">
                <SearchInput
                  aria-label={searchLabel}
                  placeholder={searchLabel}
                  value={keyword}
                  onValueChange={setKeyword}
                />
              </div>
              {shouldShowBreadcrumb && (
                <SelectedGroupsBreadcrumb
                  groups={selectedGroupsForBreadcrumb}
                  onChange={setSelectedGroupsForBreadcrumb}
                />
              )}
              {hasResults && (
                <ul className="p-1">
                  {candidates.map((subject) => (
                    <SubjectItem
                      key={`${subject.subjectType}:${subject.subjectId}`}
                      subject={subject}
                      selected={isSubjectSelected(subject)}
                      onToggle={() => handleSubjectToggle(subject)}
                      onExpandGroup={(group) =>
                        setSelectedGroupsForBreadcrumb((groups) => [...groups, group])
                      }
                    />
                  ))}
                </ul>
              )}
              <div
                role="status"
                aria-live="polite"
                aria-atomic="true"
                className={
                  isLoading || statusText
                    ? 'flex min-h-7 items-center justify-center px-2 py-0.5 system-sm-regular text-text-tertiary'
                    : 'h-0'
                }
              >
                {isLoading ? (
                  <>
                    <SpinnerIcon />
                    <span className="sr-only">{t(($) => $.loading, { ns: 'common' })}</span>
                  </>
                ) : (
                  <>
                    {statusText}
                    {isFetchingNextPage && (
                      <span className="sr-only">{t(($) => $.loading, { ns: 'common' })}</span>
                    )}
                  </>
                )}
              </div>
              {isFetchingNextPage && (
                <div className="flex w-full justify-center">
                  <SpinnerIcon />
                </div>
              )}
              <div ref={anchorRef} className="h-0" />
            </ScrollAreaContent>
          </ScrollAreaViewport>
          <ScrollAreaScrollbar>
            <ScrollAreaThumb />
          </ScrollAreaScrollbar>
        </ScrollArea>
      </PopoverContent>
    </Popover>
  )
}
