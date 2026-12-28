import type { TextDirection } from '@langgenius/dify-ui/direction-provider'
import { DirectionProvider } from '@langgenius/dify-ui/direction-provider'
import { SegmentedControl, SegmentedControlItem } from '@langgenius/dify-ui/segmented-control'
import {
  Slider,
  SliderControl,
  SliderIndicator,
  SliderLabel,
  SliderThumb,
  SliderTrack,
  SliderValue,
} from '@langgenius/dify-ui/slider'
import { Tabs, TabsIndicator, TabsList, TabsPanel, TabsTab } from '@langgenius/dify-ui/tabs'
import * as React from 'react'

const copy = {
  ltr: {
    lang: 'en',
    tabsLabel: 'Model settings',
    tabs: [
      {
        value: 'prompt',
        label: 'Prompt',
        panel: 'Instructions the model follows in every conversation.',
      },
      {
        value: 'parameters',
        label: 'Parameters',
        panel: 'Temperature, top P and the maximum number of tokens.',
      },
      { value: 'debug', label: 'Debug', panel: 'Send test messages and inspect each run.' },
    ],
    temperature: 'Temperature',
  },
  rtl: {
    lang: 'ar',
    tabsLabel: 'إعدادات النموذج',
    tabs: [
      { value: 'prompt', label: 'الموجّه', panel: 'التعليمات التي يتبعها النموذج في كل محادثة.' },
      {
        value: 'parameters',
        label: 'المعلمات',
        panel: 'درجة الحرارة وقيمة Top P والحد الأقصى للرموز.',
      },
      { value: 'debug', label: 'تصحيح الأخطاء', panel: 'أرسل رسائل تجريبية وافحص كل تشغيل.' },
    ],
    temperature: 'درجة الحرارة',
  },
} as const

export function DirectionProviderHeroDemo() {
  const [direction, setDirection] = React.useState<TextDirection>('rtl')
  const text = copy[direction]

  return (
    <div className="flex w-full max-w-96 flex-col gap-4">
      <SegmentedControl
        aria-label="Text direction"
        value={direction}
        onValueChange={setDirection}
        className="self-center"
      >
        <SegmentedControlItem value="ltr">Left to right</SegmentedControlItem>
        <SegmentedControlItem value="rtl">Right to left</SegmentedControlItem>
      </SegmentedControl>
      <DirectionProvider direction={direction}>
        <div
          dir={direction}
          lang={text.lang}
          className="flex flex-col gap-4 rounded-xl border border-divider-subtle bg-background-body p-4"
        >
          <Tabs defaultValue="prompt">
            <TabsList aria-label={text.tabsLabel} className="border-b border-divider-subtle">
              {text.tabs.map((tab) => (
                <TabsTab key={tab.value} value={tab.value}>
                  {tab.label}
                </TabsTab>
              ))}
              <TabsIndicator />
            </TabsList>
            {text.tabs.map((tab) => (
              <TabsPanel
                key={tab.value}
                value={tab.value}
                className="mt-1 rounded-lg px-2 py-2.5 system-sm-regular text-text-secondary"
              >
                {tab.panel}
              </TabsPanel>
            ))}
          </Tabs>
          <Slider defaultValue={0.7} min={0} max={2} step={0.1} className="flex-col gap-1">
            <div className="flex items-center justify-between">
              <SliderLabel>{text.temperature}</SliderLabel>
              <SliderValue className="system-sm-medium text-text-secondary tabular-nums" />
            </div>
            <SliderControl>
              <SliderTrack>
                <SliderIndicator />
                <SliderThumb />
              </SliderTrack>
            </SliderControl>
          </Slider>
        </div>
      </DirectionProvider>
    </div>
  )
}
