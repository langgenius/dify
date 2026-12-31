import type { ConsoleHumanInputFormDefinitionResponse } from '@dify/contracts/api/console/form/types.gen'
import type { HumanInputFormDefinition } from '@/features/human-input/form/types'
import { zFormInputConfig, zUserActionConfig } from '@dify/contracts/api/web/zod.gen'
import * as z from 'zod'
import { normalizeHumanInputFormInput } from '@/app/components/workflow/nodes/human-input/shared/types'

// The generated Console contract leaves the classic definition untyped.
const zClassicFormDefinition = z.object({
  rendered_content: z.string(),
  inputs: z.array(zFormInputConfig),
  user_actions: z.array(zUserActionConfig),
  default_values: z.record(z.string(), z.unknown()),
  expiration_time: z.int(),
})

// Form fields hold text; the public form API converts these defaults on the server.
const toDefaultText = (value: unknown) => {
  if (value === null || value === undefined) return ''
  return typeof value === 'string' ? value : JSON.stringify(value)
}

export const normalizeBackstageFormDefinition = (
  response: ConsoleHumanInputFormDefinitionResponse,
): HumanInputFormDefinition => {
  const form = zClassicFormDefinition.parse(response)
  return {
    formContent: form.rendered_content,
    inputs: form.inputs.map(normalizeHumanInputFormInput),
    resolvedDefaultValues: Object.fromEntries(
      Object.entries(form.default_values).map(([name, value]) => [name, toDefaultText(value)]),
    ),
    actions: form.user_actions,
    expirationTime: form.expiration_time,
  }
}
