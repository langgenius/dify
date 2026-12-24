import type { ApiBasedExtensionResponse } from '@dify/contracts/api/console/api-based-extension/types.gen'
import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'
import { Empty } from './empty'
import { Item, ItemSkeleton } from './item'
import { ApiBasedExtensionModal } from './modal'

type ApiBasedExtensionDialogState =
  | {
      mode: 'create'
    }
  | {
      mode: 'edit'
      apiBasedExtension: ApiBasedExtensionResponse
    }
  | null

type ApiBasedExtensionPageProps = {
  layout?: (parts: { body: ReactNode; toolbar: ReactNode }) => ReactNode
}

function ApiBasedExtensionListSkeleton() {
  const { t } = useTranslation(['common'])

  return (
    <div role="status" aria-label={t(($) => $.loading, { ns: 'common' })}>
      {Array.from({ length: 2 }, (_, index) => (
        <ItemSkeleton key={index} />
      ))}
    </div>
  )
}

export function ApiBasedExtensionPage({ layout }: ApiBasedExtensionPageProps = {}) {
  const { t } = useTranslation(['common'])
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canManage = hasPermission(workspacePermissionKeys, 'api_extension.manage')
  const { data: apiBasedExtensions = [], isPending: isLoading } = useQuery(
    consoleQuery.apiBasedExtension.get.queryOptions(),
  )
  const [dialogState, setDialogState] = useState<ApiBasedExtensionDialogState>(null)
  const [keywords, setKeywords] = useState('')

  const filteredApiBasedExtensions = useMemo(() => {
    const query = keywords.trim().toLowerCase()
    if (!query) return apiBasedExtensions

    return apiBasedExtensions.filter((apiBasedExtension) => {
      return (
        apiBasedExtension.name.toLowerCase().includes(query) ||
        apiBasedExtension.api_endpoint.toLowerCase().includes(query)
      )
    })
  }, [apiBasedExtensions, keywords])
  const hasApiBasedExtensions = apiBasedExtensions.length > 0
  const hasSearchKeywords = keywords.trim().length > 0
  const hasNoSearchResults =
    !isLoading && hasApiBasedExtensions && hasSearchKeywords && !filteredApiBasedExtensions.length

  const handleOpenApiBasedExtensionModal = () => {
    if (!canManage) return

    setDialogState({
      mode: 'create',
    })
  }
  const handleEditApiBasedExtension = (apiBasedExtension: ApiBasedExtensionResponse) => {
    if (!canManage) return

    setDialogState({
      mode: 'edit',
      apiBasedExtension,
    })
  }
  const handleApiBasedExtensionSaved = () => {
    setDialogState(null)
  }
  const handleApiBasedExtensionModalOpenChange = (open: boolean) => {
    if (!open) setDialogState(null)
  }

  const toolbar = (
    <div className="flex w-full items-center justify-between gap-2">
      <SearchInput className="w-50" value={keywords} onValueChange={setKeywords} />
      <Button variant="secondary" disabled={!canManage} onClick={handleOpenApiBasedExtensionModal}>
        <span className="i-ri-add-line size-4" aria-hidden="true" />
        {t(($) => $['apiBasedExtension.add'], { ns: 'common' })}
      </Button>
    </div>
  )

  const body = (
    <>
      {isLoading && <ApiBasedExtensionListSkeleton />}
      {!isLoading && !hasApiBasedExtensions && <Empty />}
      <div
        role="status"
        aria-atomic="true"
        className={
          hasNoSearchResults ? 'py-10 text-center system-sm-regular text-text-tertiary' : 'sr-only'
        }
      >
        {hasNoSearchResults
          ? t(($) => $['dataSource.notion.selector.noSearchResult'], { ns: 'common' })
          : ''}
      </div>
      {!isLoading &&
        !!filteredApiBasedExtensions.length &&
        filteredApiBasedExtensions.map((item, index) => (
          <div
            key={item.id}
            data-step-by-step-tour-target={
              index === 0 ? STEP_BY_STEP_TOUR_TARGETS.integrationCustomEndpointEmpty : undefined
            }
          >
            <Item
              apiBasedExtension={item}
              onEdit={handleEditApiBasedExtension}
              canManage={canManage}
            />
          </div>
        ))}
      {dialogState?.mode === 'create' && (
        <ApiBasedExtensionModal
          open
          mode="create"
          onOpenChange={handleApiBasedExtensionModalOpenChange}
          onSaved={handleApiBasedExtensionSaved}
        />
      )}
      {dialogState?.mode === 'edit' && (
        <ApiBasedExtensionModal
          open
          mode="edit"
          apiBasedExtension={dialogState.apiBasedExtension}
          onOpenChange={handleApiBasedExtensionModalOpenChange}
          onSaved={handleApiBasedExtensionSaved}
        />
      )}
    </>
  )

  if (layout) return layout({ body, toolbar })

  return (
    <>
      <div className="mb-3">{toolbar}</div>
      {body}
    </>
  )
}
