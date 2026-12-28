import type { ApiBasedExtensionResponse } from '@dify/contracts/api/console/api-based-extension/types.gen'
import type { DialogHandle } from '@langgenius/dify-ui/dialog'
import type { ReactNode } from 'react'
import { Button } from '@langgenius/dify-ui/button'
import { createDialogHandle, Dialog, DialogTrigger } from '@langgenius/dify-ui/dialog'
import { useIsMutating, useQuery } from '@tanstack/react-query'
import { useAtomValue } from 'jotai'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { LoadError } from '@/app/components/base/load-error'
import { SearchInput } from '@/app/components/base/search-input'
import { STEP_BY_STEP_TOUR_TARGETS } from '@/app/components/step-by-step-tour/target-registry'
import { workspacePermissionKeysAtom } from '@/context/permission-state'
import { consoleQuery } from '@/service/console'
import { hasPermission } from '@/utils/permission'
import { ApiBasedExtensionDialogContent } from './dialog-content'
import { Empty } from './empty'
import { Item, ItemSkeleton } from './item'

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

type ExtensionDialogHandle = DialogHandle<ApiBasedExtensionResponse | undefined>

function ApiBasedExtensionToolbar({
  canManage,
  dialogHandle,
  keywords,
  onKeywordsChange,
}: {
  canManage: boolean
  dialogHandle: ExtensionDialogHandle
  keywords: string
  onKeywordsChange: (value: string) => void
}) {
  const { t } = useTranslation(['common'])

  return (
    <div className="flex w-full items-center justify-between gap-2">
      <SearchInput className="w-50" value={keywords} onValueChange={onKeywordsChange} />
      <DialogTrigger
        handle={dialogHandle}
        payload={undefined}
        disabled={!canManage}
        render={<Button variant="secondary" />}
      >
        <span className="i-ri-add-line size-4" aria-hidden="true" />
        {t(($) => $['apiBasedExtension.add'], { ns: 'common' })}
      </DialogTrigger>
    </div>
  )
}

function ApiBasedExtensionBody({
  canManage,
  dialogHandle,
  keywords,
}: {
  canManage: boolean
  dialogHandle: ExtensionDialogHandle
  keywords: string
}) {
  const { t } = useTranslation(['common'])
  const extensionsQuery = useQuery(consoleQuery.apiBasedExtension.get.queryOptions())
  const isSaving =
    useIsMutating({
      mutationKey: consoleQuery.apiBasedExtension.post.key({ type: 'mutation' }),
    }) +
      useIsMutating({
        mutationKey: consoleQuery.apiBasedExtension.byId.post.key({ type: 'mutation' }),
      }) >
    0
  const extensions = extensionsQuery.data ?? []
  const search = keywords.trim().toLowerCase()
  const foundExtensions = extensions.filter(
    ({ name, api_endpoint }) =>
      name.toLowerCase().includes(search) || api_endpoint.toLowerCase().includes(search),
  )
  const hasNoSearchResults = extensions.length > 0 && foundExtensions.length === 0

  return (
    <>
      {extensionsQuery.isPending && <ApiBasedExtensionListSkeleton />}
      {extensionsQuery.isLoadingError && (
        <LoadError onRetry={() => void extensionsQuery.refetch()} />
      )}
      {extensionsQuery.data?.length === 0 && <Empty />}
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
      {foundExtensions.map((item, index) => (
        <div
          key={item.id}
          data-step-by-step-tour-target={
            index === 0 ? STEP_BY_STEP_TOUR_TARGETS.integrationCustomEndpointEmpty : undefined
          }
        >
          <Item apiBasedExtension={item} canManage={canManage} dialogHandle={dialogHandle} />
        </div>
      ))}
      <Dialog
        handle={dialogHandle}
        disablePointerDismissal
        onOpenChange={(open, details) => {
          if (!open && isSaving && details.reason !== 'imperative-action') details.cancel()
        }}
      >
        {({ payload: apiBasedExtension }) => (
          <ApiBasedExtensionDialogContent
            apiBasedExtension={apiBasedExtension}
            onSaved={() => dialogHandle.close()}
          />
        )}
      </Dialog>
    </>
  )
}

type ApiBasedExtensionPageProps = {
  layout: (parts: { body: ReactNode; toolbar: ReactNode }) => ReactNode
}

export function ApiBasedExtensionPage({ layout }: ApiBasedExtensionPageProps) {
  const workspacePermissionKeys = useAtomValue(workspacePermissionKeysAtom)
  const canManage = hasPermission(workspacePermissionKeys, 'api_extension.manage')
  const [dialogHandle] = useState<ExtensionDialogHandle>(() => createDialogHandle())
  const [keywords, setKeywords] = useState('')

  return layout({
    toolbar: (
      <ApiBasedExtensionToolbar
        canManage={canManage}
        dialogHandle={dialogHandle}
        keywords={keywords}
        onKeywordsChange={setKeywords}
      />
    ),
    body: (
      <ApiBasedExtensionBody
        canManage={canManage}
        dialogHandle={dialogHandle}
        keywords={keywords}
      />
    ),
  })
}
