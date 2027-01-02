import { TextLink } from '..'
import { describeVisual } from '../../../test-utils/visual-test'

describeVisual('text-link', {
  matrix: {
    width: 440,
    padding: 16,
    render: () => (
      <div className="flex flex-col gap-4">
        <div className="flex flex-col gap-1.5">
          <div className="system-xs-medium text-text-tertiary">underline="always" (default)</div>
          <p className="system-sm-regular text-text-secondary">
            Read the <TextLink href="#guide">deployment guide</TextLink> or visit the{' '}
            <TextLink href="https://docs.dify.ai" target="_blank">
              API documentation
            </TextLink>{' '}
            for details.
          </p>
        </div>

        <div className="flex flex-col gap-1.5">
          <div className="system-xs-medium text-text-tertiary">underline="hover"</div>
          <div className="flex items-center gap-4 system-sm-medium">
            <TextLink href="#members" underline="hover">
              Manage members
            </TextLink>
            <TextLink href="https://docs.dify.ai" target="_blank" underline="hover">
              External reference
            </TextLink>
          </div>
        </div>

        <div className="flex flex-col gap-1.5">
          <div className="system-xs-medium text-text-tertiary">truncated flex &amp; RTL</div>
          <div className="w-40">
            <TextLink
              href="https://docs.dify.ai"
              target="_blank"
              underline="hover"
              className="flex items-center overflow-hidden system-xs-medium"
            >
              <span className="min-w-0 truncate">How to configure Firecrawl API key</span>
            </TextLink>
          </div>
          <p dir="rtl" lang="ar" className="system-sm-regular text-text-secondary">
            اقرأ{' '}
            <TextLink href="https://docs.dify.ai" target="_blank">
              دليل التثبيت
            </TextLink>{' '}
            قبل البدء.
          </p>
        </div>
      </div>
    ),
  },
})
