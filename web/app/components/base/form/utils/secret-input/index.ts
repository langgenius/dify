import type { AnyFormApi } from '@tanstack/react-form'
import type { FormSchema } from '@/app/components/base/form/types'
import { FormTypeEnum } from '@/app/components/base/form/types'

/** Tells the server to keep the secret it has stored. */
const KEEP_SAVED_SECRET = '[__HIDDEN__]'

/**
 * The form's values, with every unchanged saved secret replaced by the server's placeholder.
 *
 * The server returns saved secrets masked, so a mask must never be sent back as a value. Whether a
 * secret changed is a fact of the editing session: it did not while nobody has edited it, whether or
 * not its field was ever shown, or once it reads as it did before the edit again. `savedValues` are
 * therefore the ones the edit started from, not the latest the server returned. A secret they do not
 * hold is sent as it is, since the placeholder would stand for nothing.
 */
export function getValuesKeepingSavedSecrets(
  formSchemas: FormSchema[],
  form: AnyFormApi,
  savedValues: Record<string, unknown>,
) {
  const values: Record<string, unknown> = { ...form.state.values }
  for (const { name, type } of formSchemas) {
    if (type !== FormTypeEnum.secretInput || !savedValues[name]) continue
    if (!form.getFieldMeta(name)?.isDirty || values[name] === savedValues[name])
      values[name] = KEEP_SAVED_SECRET
  }
  return values
}
