import { creditUsage, exactCredits, overviewCredits } from '../format'

describe('AI credit displays', () => {
  it.each([
    ['0', '0', '0.000000'],
    ['1', '<0.01', '0.000001'],
    ['9999', '<0.01', '0.009999'],
    ['10000', '0.01', '0.010000'],
    ['14999', '0.01', '0.014999'],
    ['15000', '0.02', '0.015000'],
    ['95000', '0.1', '0.095000'],
    ['999995000', '1,000', '999.995000'],
    ['1987654321', '1,987.65', '1,987.654321'],
    ['2500000000', '2,500', '2,500.000000'],
    ['512345679', '512.35', '512.345679'],
    ['-20000', '0', '-0.020000'],
    ['9223372036854774999', '9,223,372,036,854.77', '9,223,372,036,854.774999'],
    ['-9223372036854775808', '0', '-9,223,372,036,854.775808'],
  ])('renders %s without rounding through a float', (minor, short, full) => {
    expect(overviewCredits(minor)).toBe(short)
    expect(exactCredits(minor)).toBe(full)
  })

  it('adds a plus only for a positive ledger delta', () => {
    expect(exactCredits('2500000000', true)).toBe('+2,500.000000')
    expect(exactCredits('-35', true)).toBe('-0.000035')
    expect(exactCredits('0', true)).toBe('0.000000')
  })

  it('uses unrounded amounts at both thresholds and clamps only the bar', () => {
    expect(creditUsage('200', '250')).toEqual({
      used: 50n,
      percent: 20,
      low: false,
      exhausted: false,
    })
    expect(creditUsage('250', '250').percent).toBe(0)
    expect(creditUsage('251', '250').percent).toBe(0)
    expect(creditUsage('900000000000000001', '9000000000000000000').low).toBe(false)
    expect(creditUsage('900000000000000000', '9000000000000000000').low).toBe(true)
    expect(creditUsage('1', '250').low).toBe(true)
    expect(creditUsage('0', '250').exhausted).toBe(true)
    expect(creditUsage('-1', '250')).toEqual({
      used: 251n,
      percent: 100,
      low: false,
      exhausted: true,
    })
    expect(creditUsage('0', '0')).toMatchObject({ exhausted: false, percent: 0 })
    expect(creditUsage('2499999999', '2500000000').percent).toBeCloseTo(0.00000004, 12)
  })
})
