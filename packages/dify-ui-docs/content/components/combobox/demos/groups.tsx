import {
  Combobox,
  ComboboxClear,
  ComboboxCollection,
  ComboboxEmpty,
  ComboboxGroup,
  ComboboxGroupLabel,
  ComboboxInput,
  ComboboxInputGroup,
  ComboboxInputTrigger,
  ComboboxItem,
  ComboboxItemIndicator,
  ComboboxItemText,
  ComboboxList,
  ComboboxPopup,
  ComboboxPortal,
  ComboboxPositioner,
  ComboboxSeparator,
  ComboboxStatus,
  useComboboxFilteredItems,
} from '@langgenius/dify-ui/combobox'
import { Field, FieldDescription, FieldLabel } from '@langgenius/dify-ui/field'
import * as React from 'react'

type Activity = {
  value: string
  label: string
}

type ActivityGroup = {
  label: string
  items: Activity[]
}

const activityGroups: ActivityGroup[] = [
  {
    label: 'Outdoors',
    items: [
      { value: 'hiking', label: 'Hiking' },
      { value: 'cycling', label: 'Cycling' },
      { value: 'kayaking', label: 'Kayaking' },
      { value: 'surfing', label: 'Surfing' },
    ],
  },
  {
    label: 'Culture',
    items: [
      { value: 'museums', label: 'Museums' },
      { value: 'architecture', label: 'Architecture walk' },
      { value: 'live-music', label: 'Live music' },
      { value: 'food-market', label: 'Food market' },
    ],
  },
  {
    label: 'Relaxation',
    items: [
      { value: 'spa', label: 'Spa day' },
      { value: 'beach', label: 'Beach day' },
      { value: 'hot-springs', label: 'Hot springs' },
      { value: 'wine-tasting', label: 'Wine tasting' },
    ],
  },
  {
    label: 'Family',
    items: [
      { value: 'aquarium', label: 'Aquarium' },
      { value: 'zoo', label: 'Zoo' },
      { value: 'theme-park', label: 'Theme park' },
      { value: 'science-museum', label: 'Science museum' },
    ],
  },
]

function GroupedActivityList() {
  const groups = useComboboxFilteredItems<ActivityGroup>()
  const matchCount = groups.reduce((total, group) => total + group.items.length, 0)

  return (
    <React.Fragment>
      <ComboboxStatus className="border-b-[0.5px] border-divider-subtle py-1.5 system-xs-regular tabular-nums">
        {matchCount > 0 ? `${matchCount} ${matchCount === 1 ? 'activity' : 'activities'}` : ''}
      </ComboboxStatus>
      <ComboboxEmpty>No activity matches.</ComboboxEmpty>
      <ComboboxList<ActivityGroup>>
        {(group, index) => (
          <ComboboxGroup<Activity> key={group.label} items={group.items}>
            {index > 0 && <ComboboxSeparator />}
            <ComboboxGroupLabel>{group.label}</ComboboxGroupLabel>
            <ComboboxCollection<Activity>>
              {(activity) => (
                <ComboboxItem<Activity> key={activity.value} value={activity}>
                  <ComboboxItemText>{activity.label}</ComboboxItemText>
                  <ComboboxItemIndicator />
                </ComboboxItem>
              )}
            </ComboboxCollection>
          </ComboboxGroup>
        )}
      </ComboboxList>
    </React.Fragment>
  )
}

export function ComboboxGroupsDemo() {
  return (
    <Field name="activity" className="w-full max-w-72">
      <FieldLabel>Activity</FieldLabel>
      <Combobox items={activityGroups}>
        <ComboboxInputGroup>
          <ComboboxInput placeholder="e.g. Hiking" />
          <ComboboxClear />
          <ComboboxInputTrigger />
        </ComboboxInputGroup>
        <ComboboxPortal>
          <ComboboxPositioner>
            <ComboboxPopup>
              <GroupedActivityList />
            </ComboboxPopup>
          </ComboboxPositioner>
        </ComboboxPortal>
      </Combobox>
      <FieldDescription>Empty groups hide automatically as you filter.</FieldDescription>
    </Field>
  )
}
