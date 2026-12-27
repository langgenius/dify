import type { ReactNode } from 'react'
import type { Collection } from '../types'
import { IconButton } from '@langgenius/dify-ui/icon-button'
import { Sheet, SheetClose, SheetContent, SheetTitle } from '@langgenius/dify-ui/sheet'
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { useLocale } from '#i18n'
import Icon from '@/app/components/plugins/card/base/card-icon'
import Description from '@/app/components/plugins/card/base/description'
import OrgInfo from '@/app/components/plugins/card/base/org-info'
import { getPluginLanguage } from '@/i18n/metadata'
import { CollectionType } from '../types'
import { BuiltInToolDetail } from './built-in-tool-detail'
import { CustomToolDetail } from './custom-tool-detail'
import { ModelToolDetail } from './model-tool-detail'
import { WorkflowToolDetail } from './workflow-tool-detail'

type ProviderDetailProps = {
  collection?: Collection
  onHide: () => void
  /** Called after the credentials of a model provider are saved. */
  onRefreshData?: () => void
}

type ProviderDetailContentProps = {
  children: ReactNode
  collection: Collection
}

function ProviderDetailContent({ children, collection }: ProviderDetailContentProps) {
  const { t } = useTranslation(['common', 'tools'])
  const language = getPluginLanguage(useLocale())

  return (
    <div className="flex min-h-0 flex-1 flex-col p-4">
      <div className="shrink-0">
        <div className="mb-3 flex">
          <Icon
            src={collection.icon}
            darkSrc={collection.icon_dark}
            category={collection.type === CollectionType.mcp ? 'mcp' : 'tool'}
          />
          <div className="ms-3 w-0 grow">
            <div className="flex h-5 items-center">
              <SheetTitle className="sr-only">{collection.label[language]}</SheetTitle>
              <div
                aria-hidden="true"
                className="truncate system-md-semibold text-text-secondary"
                title={collection.label[language]}
              >
                {collection.label[language]}
              </div>
            </div>
            <div className="mt-0.5 mb-1 flex h-4 items-center justify-between">
              {collection.type === CollectionType.workflow ||
              collection.type === CollectionType.custom ? (
                <div className="truncate system-xs-regular text-text-tertiary">
                  {collection.author &&
                    `${t(($) => $.author, { ns: 'tools' })} ${collection.author}`}
                </div>
              ) : (
                <OrgInfo
                  packageNameClassName="w-auto"
                  orgName={collection.author}
                  packageName={collection.name}
                />
              )}
            </div>
          </div>
          <div className="flex gap-1">
            <SheetClose
              render={
                <IconButton size="lg" aria-label={t(($) => $['operation.close'], { ns: 'common' })}>
                  <span aria-hidden="true" className="i-ri-close-line size-4" />
                </IconButton>
              }
            />
          </div>
        </div>
      </div>
      {!!collection.description[language] && (
        <Description text={collection.description[language]} descriptionLineRows={2}></Description>
      )}
      {children}
    </div>
  )
}

const ProviderDetail = ({ collection, onHide, onRefreshData }: ProviderDetailProps) => {
  const [shownCollection, setShownCollection] = useState(collection)
  if (collection && collection !== shownCollection) setShownCollection(collection)

  return (
    <Sheet
      open={!!collection}
      modal={false}
      disablePointerDismissal
      onOpenChange={(open) => {
        if (!open) onHide()
      }}
      onOpenChangeComplete={(open) => {
        if (!open) setShownCollection(undefined)
      }}
    >
      <SheetContent className="w-100">
        {shownCollection && (
          <ProviderDetailContent
            key={`${shownCollection.type}:${shownCollection.id}`}
            collection={shownCollection}
          >
            {shownCollection.type === CollectionType.custom ? (
              <CustomToolDetail collection={shownCollection} onDeleted={onHide} />
            ) : shownCollection.type === CollectionType.workflow ? (
              <WorkflowToolDetail collection={shownCollection} onDeleted={onHide} />
            ) : shownCollection.type === CollectionType.model ? (
              <ModelToolDetail collection={shownCollection} onCredentialSaved={onRefreshData} />
            ) : (
              <BuiltInToolDetail collection={shownCollection} />
            )}
          </ProviderDetailContent>
        )}
      </SheetContent>
    </Sheet>
  )
}

export default ProviderDetail
