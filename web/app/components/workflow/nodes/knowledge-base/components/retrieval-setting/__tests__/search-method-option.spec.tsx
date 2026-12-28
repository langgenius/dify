import type { SearchMethodOptionProps } from '../search-method-option'
import { Field } from '@langgenius/dify-ui/field'
import { Fieldset, FieldsetLegend } from '@langgenius/dify-ui/fieldset'
import { RadioGroup } from '@langgenius/dify-ui/radio-group'
import { screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { RerankingModeEnum as HybridSearchModeEnum, WeightedScoreEnum } from '@/models/datasets'
import {
  createCatalogModelFixture,
  createModelCatalogFixture,
  seedModelProviderQueries,
} from '@/test/console/model-provider'
import { createConsoleQueryClient } from '@/test/console/query-data'
import { renderWithConsoleQuery } from '@/test/console/render'
import { createNuqsTestRenderer } from '@/test/nuqs-testing'
import { RETRIEVE_METHOD as RetrievalSearchMethodEnum } from '@/types/app'
import { SearchMethodOption } from '../search-method-option'

const render = createNuqsTestRenderer((ui) => {
  const queryClient = createConsoleQueryClient()
  seedModelProviderQueries(queryClient, [
    createModelCatalogFixture({
      models: [
        createCatalogModelFixture({
          model: 'reranker',
          model_type: 'rerank',
          label: { en_US: 'Reranker' },
        }),
      ],
    }),
  ])
  return renderWithConsoleQuery(ui, { queryClient })
})

const hybridSearchModeOptions = [
  {
    id: HybridSearchModeEnum.WeightedScore,
    title: 'Weighted mode',
    description: 'Use weighted score',
  },
  {
    id: HybridSearchModeEnum.RerankingModel,
    title: 'Rerank mode',
    description: 'Use reranking model',
  },
]

const weightedScore = {
  weight_type: WeightedScoreEnum.Customized,
  vector_setting: {
    vector_weight: 0.8,
    embedding_provider_name: 'openai',
    embedding_model_name: 'text-embedding-3-large',
  },
  keyword_setting: {
    keyword_weight: 0.2,
  },
}

const createProps = () => ({
  option: {
    id: RetrievalSearchMethodEnum.semantic,
    iconClassName: 'i-custom-vender-knowledge-vector-search',
    title: 'Semantic title',
    description: 'Semantic description',
    effectColor: 'purple',
  },
  searchMethod: RetrievalSearchMethodEnum.semantic,
  onRetrievalSearchMethodChange: vi.fn(),
  hybridSearch: {
    mode: HybridSearchModeEnum.WeightedScore,
    options: hybridSearchModeOptions,
    onModeChange: vi.fn(),
    weightedScore,
    onWeightedScoreChange: vi.fn(),
  },
  reranking: {
    enabled: false,
    onEnabledChange: vi.fn(),
    rerankingModel: {
      reranking_provider_name: '',
      reranking_model_name: '',
    },
    onRerankingModelChange: vi.fn(),
    showMultiModalTip: false,
  },
  retrievalParameters: {
    topK: {
      value: 3,
      onChange: vi.fn(),
    },
    scoreThreshold: {
      value: 0.5,
      onChange: vi.fn(),
      enabled: true,
      onEnabledChange: vi.fn(),
    },
  },
})

function renderSearchMethodOption(
  props: SearchMethodOptionProps & {
    onRetrievalSearchMethodChange: (value: RetrievalSearchMethodEnum) => void
  },
) {
  const { onRetrievalSearchMethodChange, ...optionProps } = props

  render(
    <Field name="retrieval_search_method">
      <Fieldset
        render={
          <RadioGroup
            value={props.searchMethod}
            onValueChange={(value) => onRetrievalSearchMethodChange(value)}
          />
        }
      >
        <FieldsetLegend>Retrieval search method</FieldsetLegend>
        <SearchMethodOption {...optionProps} />
      </Fieldset>
    </Field>,
  )
}

describe('SearchMethodOption', () => {
  it('should notify retrieval changes when an inactive option is selected', async () => {
    const user = userEvent.setup()
    const props = createProps()
    const fullTextProps = {
      ...props,
      option: {
        ...props.option,
        id: RetrievalSearchMethodEnum.fullText,
        title: 'Full-text title',
      },
    }

    renderSearchMethodOption(fullTextProps)

    expect(screen.getByText('Full-text title')).toBeInTheDocument()

    await user.click(screen.getByText('Full-text title'))

    expect(props.onRetrievalSearchMethodChange).toHaveBeenCalledWith(
      RetrievalSearchMethodEnum.fullText,
    )
  })

  it('should render hybrid weighted-score controls without reranking model selector', async () => {
    const user = userEvent.setup()
    const props = createProps()
    const hybridProps = {
      ...props,
      option: {
        ...props.option,
        id: RetrievalSearchMethodEnum.hybrid,
        title: 'Hybrid title',
      },
      searchMethod: RetrievalSearchMethodEnum.hybrid,
      hybridSearch: {
        ...props.hybridSearch,
        mode: HybridSearchModeEnum.WeightedScore,
      },
      reranking: {
        ...props.reranking,
        showMultiModalTip: true,
      },
    }

    renderSearchMethodOption(hybridProps)

    expect(screen.getByText('Weighted mode')).toBeInTheDocument()
    expect(screen.getByText('Rerank mode')).toBeInTheDocument()
    expect(screen.getByTitle('dataset.weightedScore.semantic')).toBeVisible()
    expect(screen.getByTitle('dataset.weightedScore.keyword')).toBeVisible()
    expect(
      screen.queryByText('modelProvider.modelProvider.rerankModel.key'),
    ).not.toBeInTheDocument()
    expect(
      screen.queryByText('datasetSettings.form.retrievalSetting.multiModalTip'),
    ).not.toBeInTheDocument()

    await user.click(screen.getByText('Rerank mode'))

    expect(props.hybridSearch.onModeChange).toHaveBeenCalledWith(
      HybridSearchModeEnum.RerankingModel,
    )
  })

  it('should render the hybrid reranking selector when reranking mode is selected', async () => {
    const user = userEvent.setup()
    const props = createProps()
    const hybridProps = {
      ...props,
      option: {
        ...props.option,
        id: RetrievalSearchMethodEnum.hybrid,
        title: 'Hybrid title',
      },
      searchMethod: RetrievalSearchMethodEnum.hybrid,
      hybridSearch: {
        ...props.hybridSearch,
        mode: HybridSearchModeEnum.RerankingModel,
      },
      reranking: {
        ...props.reranking,
        showMultiModalTip: true,
      },
    }

    renderSearchMethodOption(hybridProps)

    await user.click(screen.getByRole('button', { name: 'plugin.detailPanel.configureModel' }))
    await user.click(await screen.findByRole('button', { name: /Reranker/ }))
    expect(props.reranking.onRerankingModelChange).toHaveBeenCalledWith({
      reranking_provider_name: 'openai',
      reranking_model_name: 'reranker',
    })
    expect(
      screen.queryByText('modelProvider.modelProvider.rerankModel.key'),
    ).not.toBeInTheDocument()
    expect(screen.queryByText('dataset.weightedScore.semantic')).not.toBeInTheDocument()
    expect(
      screen.getByText('datasetSettings.form.retrievalSetting.multiModalTip'),
    ).toBeInTheDocument()
  })

  it('should hide the score-threshold control for keyword search', async () => {
    const user = userEvent.setup()
    const props = createProps()
    const keywordProps = {
      ...props,
      option: {
        ...props.option,
        id: RetrievalSearchMethodEnum.keywordSearch,
        title: 'Keyword title',
      },
      searchMethod: RetrievalSearchMethodEnum.keywordSearch,
    }

    renderSearchMethodOption(keywordProps)

    await user.clear(screen.getByRole('textbox'))
    await user.type(screen.getByRole('textbox'), '9')

    expect(screen.getAllByRole('textbox')).toHaveLength(1)
    expect(screen.queryAllByRole('switch')).toHaveLength(0)
    expect(props.retrievalParameters.topK.onChange).toHaveBeenCalledWith(9)
  })
})
