import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import { Switch } from '@langgenius/dify-ui/switch'

const features = [
  {
    name: 'suggestedQuestions',
    label: 'Follow-up suggestions',
    description: 'Suggest three questions after each answer.',
    enabled: true,
  },
  {
    name: 'citations',
    label: 'Citations',
    description: 'Show the knowledge sources behind each answer.',
    enabled: false,
  },
  {
    name: 'speechToText',
    label: 'Speech to text',
    description: 'Let users dictate messages with their microphone.',
    enabled: true,
  },
]

export function SwitchHeroDemo() {
  return (
    <div className="flex w-full max-w-96 flex-col divide-y divide-divider-subtle rounded-xl border border-divider-subtle bg-components-panel-bg">
      {features.map((feature) => (
        <Field key={feature.name} name={feature.name} className="gap-0.5 px-4 py-3">
          <FieldLabel className="flex w-full items-center justify-between gap-4">
            {feature.label}
            <Switch defaultChecked={feature.enabled} />
          </FieldLabel>
          <FieldDescription>{feature.description}</FieldDescription>
        </Field>
      ))}
    </div>
  )
}
