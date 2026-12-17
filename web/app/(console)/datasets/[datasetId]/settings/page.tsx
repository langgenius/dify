import { useTranslation } from '#i18n'
import Form from '@/app/components/datasets/settings/form'

const Settings = () => {
  const { t } = useTranslation(['datasetSettings'])

  return (
    <div className="@container/settings relative h-full overflow-y-auto">
      <div className="flex flex-col gap-y-0.5 px-6 pt-3 pb-2">
        <h1 className="system-xl-semibold text-text-primary">{t(($) => $.title)}</h1>
        <div className="system-sm-regular text-text-tertiary">{t(($) => $.desc)}</div>
      </div>
      <Form />
    </div>
  )
}

export default Settings
