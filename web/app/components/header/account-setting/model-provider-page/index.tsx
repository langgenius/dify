import type { ReactNode } from 'react'
import { useAtomValue } from 'jotai'
import { useTranslation } from 'react-i18next'
import { SearchInput } from '@/app/components/base/search-input'
import { usePluginSettingsAccess } from '@/app/components/plugins/plugin-page/use-reference-setting'
import { PluginCategoryEnum } from '@/app/components/plugins/types'
import { UpdateSettingDialog } from '../update-setting-dialog'
import { canConfigureModelsAtom } from './atoms'
import { ModelProviderPageBody } from './model-provider-page-body'
import { SystemModelTrigger } from './system-model-selector/trigger'

type Props = {
  layout: (parts: { body: ReactNode; toolbar: ReactNode }) => ReactNode
  onSearchTextChange: (value: string) => void
  searchText: string
}

export default function ModelProviderPage({ layout, onSearchTextChange, searchText }: Props) {
  const { t } = useTranslation(['modelProvider'])
  const { canSetPluginPreferences } = usePluginSettingsAccess()
  const canConfigureModels = useAtomValue(canConfigureModelsAtom)

  return (
    <div className="relative flex min-h-0 flex-1 flex-col">
      {layout({
        toolbar: (
          <div className="flex w-full items-center justify-between gap-3">
            <SearchInput
              className="w-50 shrink-0"
              placeholder={t(($) => $['modelProvider.searchModels'], { ns: 'modelProvider' })}
              value={searchText}
              onValueChange={onSearchTextChange}
            />
            <div className="flex shrink-0 items-center justify-end gap-2">
              {canConfigureModels && <SystemModelTrigger />}
              {canSetPluginPreferences && (
                <UpdateSettingDialog category={PluginCategoryEnum.model} />
              )}
            </div>
          </div>
        ),
        body: <ModelProviderPageBody searchText={searchText} />,
      })}
    </div>
  )
}
