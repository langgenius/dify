import type { FormType } from '../../form-context'
import { Button } from '@langgenius/dify-ui/button'
import { useSelector } from '@tanstack/react-form'
import { useTranslation } from 'react-i18next'
import { useFormContext } from '../../form-context'

export type CustomActionsProps = {
  form: FormType
  isSubmitting: boolean
  canSubmit: boolean
}

type ActionsProps = {
  CustomActions?: (props: CustomActionsProps) => React.ReactNode | React.JSX.Element
}

const Actions = ({ CustomActions }: ActionsProps) => {
  const { t } = useTranslation(['common'])
  const form = useFormContext()

  const [isSubmitting, canSubmit] = useSelector(form.store, (state) => [
    state.isSubmitting,
    state.canSubmit,
  ])

  if (CustomActions) return CustomActions({ form, isSubmitting, canSubmit })

  return (
    <Button
      variant="primary"
      disabled={!canSubmit && !isSubmitting}
      loading={isSubmitting}
      onClick={() => void form.handleSubmit()}
    >
      {t(($) => $['operation.submit'], { ns: 'common' })}
    </Button>
  )
}

export default Actions
