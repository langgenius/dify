import type { SheetActions } from '@langgenius/dify-ui/sheet'
import type { Collection } from '../types'
import { Button } from '@langgenius/dify-ui/button'
import { Sheet, SheetTrigger } from '@langgenius/dify-ui/sheet'
import { keepPreviousData, useQuery } from '@tanstack/react-query'
import { useRef } from 'react'
import { useTranslation } from 'react-i18next'
import { consoleQuery } from '@/service/console'
import { EditCustomToolSheetContent } from '../edit-custom-collection-modal/edit-sheet-content'
import { useCanManageTools } from '../hooks/use-tool-permissions'
import { selectBuiltinProviderTools } from '../utils/query-select'
import { DetailList, DetailSection } from './detail-section'
import ToolItem from './tool-item'

type CustomToolDetailProps = {
  collection: Collection
  onDeleted: () => void
}

export function CustomToolDetail({ collection, onDeleted }: CustomToolDetailProps) {
  const { t } = useTranslation(['tools'])
  const canManageTools = useCanManageTools()
  const editSheetActionsRef = useRef<SheetActions>(null)
  const toolsQuery = useQuery(
    consoleQuery.workspaces.current.toolProvider.api.tools.get.queryOptions({
      input: { query: { provider: collection.name } },
      select: selectBuiltinProviderTools,
      // The key holds the provider's name, so renaming it changes the key.
      placeholderData: keepPreviousData,
      meta: { errorToast: false },
    }),
  )

  return (
    <>
      <div className="-mx-4 flex gap-1 border-b-[0.5px] border-divider-subtle px-4">
        <Sheet actionsRef={editSheetActionsRef} disablePointerDismissal>
          <SheetTrigger
            disabled={!canManageTools}
            render={<Button className="my-3 w-full shrink-0" />}
          >
            <span
              aria-hidden
              className="i-ri-equalizer-2-line size-4 text-components-button-secondary-text"
            />
            <div className="system-sm-medium text-text-secondary">
              {t(($) => $['createTool.editAction'], { ns: 'tools' })}
            </div>
          </SheetTrigger>
          <EditCustomToolSheetContent
            provider={collection.name}
            onSaved={() => editSheetActionsRef.current?.close()}
            onDeleted={() => {
              editSheetActionsRef.current?.close()
              onDeleted()
            }}
          />
        </Sheet>
      </div>
      <DetailSection query={toolsQuery}>
        {toolsQuery.data && (
          <>
            <div className="shrink-0 system-sm-semibold-uppercase text-text-secondary">
              {t(($) => $.includeToolNum, {
                ns: 'tools',
                num: toolsQuery.data.length,
                action: toolsQuery.data.length > 1 ? 'actions' : 'action',
              }).toLocaleUpperCase()}
            </div>
            <DetailList>
              {toolsQuery.data.map((tool) => (
                <ToolItem key={tool.name} collection={collection} tool={tool} isBuiltIn={false} />
              ))}
            </DetailList>
          </>
        )}
      </DetailSection>
    </>
  )
}
