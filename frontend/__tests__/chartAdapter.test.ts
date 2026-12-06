import {
  candleTimeForDecision,
  candleTimeForPattern,
  mapChartPayloadToView,
  patternsForDisplay,
  toUnixSeconds,
} from '@/utils/chartAdapter'
import type { MarketChartResponse } from '@/types'

const samplePayload = (): MarketChartResponse => ({
  symbol: 'BTCUSD',
  timeframe: '15m',
  candles: [
    { time: 1_700_000_000, open: 100, high: 101, low: 99, close: 100.5 },
    { time: 1_700_000_900, open: 100.5, high: 102, low: 100, close: 101.5 },
    { time: 1_700_001_800, open: 101.5, high: 103, low: 101, close: 102 },
  ],
  volume: [
    { time: 1_700_000_000, value: 10 },
    { time: 1_700_000_900, value: 12 },
    { time: 1_700_001_800, value: 8 },
  ],
  current_price: 102.2,
  support_zones: [
    { timeframe: '1h', price: 98, low: 97.5, high: 98.5 },
    { timeframe: '4h', price: 95, low: 94, high: 96 },
  ],
  resistance_zones: [
    { timeframe: '1h', price: 110, low: 109, high: 111 },
  ],
  invalidation_price: 97,
  active_patterns: [
    {
      time: 1_700_000_900,
      name: 'cdl_hammer',
      label: 'Hammer',
      direction: 'bullish',
      timeframe: '15m',
      kind: 'candlestick',
      price: 100.8,
    },
    {
      time: 1_700_001_800,
      name: 'chp_bear_flag',
      label: 'Bear Flag',
      direction: 'bearish',
      timeframe: '15m',
      kind: 'chart',
      price: 102.0,
    },
  ],
  trade_plan: {
    signal: 'BUY',
    entry: 101.5,
    stop_loss: 98,
    take_profit: 108,
    score: 78,
    risk_reward: 1.857,
    valid: true,
    candle_timestamp: '2023-11-14T22:20:00.000Z',
    decision_id: 'd1',
  },
})

describe('chartAdapter', () => {
  it('maps payload onto candles, price lines, markers, and zones', () => {
    const payload = samplePayload()
    // Decision time inside the second 15m candle (open 1700000900)
    payload.trade_plan.candle_timestamp = new Date(
      1_700_000_900 * 1000 + 60_000
    ).toISOString()

    const view = mapChartPayloadToView(payload)

    expect(view.candles).toHaveLength(3)
    expect(view.volume).toHaveLength(3)

    const kinds = view.priceLines.map((line) => line.kind)
    expect(kinds).toEqual(
      expect.arrayContaining(['current', 'entry', 'stop_loss', 'take_profit'])
    )
    expect(view.priceLines.find((l) => l.kind === 'entry')?.price).toBe(101.5)
    expect(view.priceLines.find((l) => l.kind === 'invalidation')?.price).toBe(97)
    expect(view.priceLines.find((l) => l.kind === 'invalidation')?.lineStyle).toBe(
      'dashed'
    )
    expect(view.priceLines.find((l) => l.kind === 'current')?.lineStyle).toBe(
      'dashed'
    )

    expect(view.markers.length).toBeGreaterThanOrEqual(3)
    const signal = view.markers.find((m) => m.shape === 'arrowUp')
    expect(signal?.time).toBe(1_700_000_900)
    const hammer = view.markers.find((m) => m.text === 'Hammer')
    expect(hammer?.shape).toBe('circle')
    expect(hammer?.position).toBe('belowBar')
    const bearFlag = view.markers.find((m) => m.text === 'Bear Flag')
    expect(bearFlag?.shape).toBe('square')
    expect(bearFlag?.position).toBe('aboveBar')
    expect(view.patterns).toHaveLength(2)

    expect(view.zones).toHaveLength(3)
    expect(view.zones.filter((z) => z.kind === 'support')).toHaveLength(2)
    expect(view.zones.filter((z) => z.kind === 'resistance')).toHaveLength(1)
    expect(view.priceLines.find((l) => l.kind === 'support:1h')?.title).toBe(
      'Support 1H'
    )
    expect(view.priceLines.find((l) => l.kind === 'resistance:1h')?.price).toBe(110)
  })

  it('prefers live price for the current-price line', () => {
    const view = mapChartPayloadToView(samplePayload(), 103.5)
    expect(view.currentPrice).toBe(103.5)
    expect(view.priceLines.find((l) => l.kind === 'current')?.price).toBe(103.5)
  })

  it('omits directional overlays on HOLD but keeps pattern markers', () => {
    const payload = samplePayload()
    payload.trade_plan = {
      ...payload.trade_plan,
      signal: 'HOLD',
      entry: null,
      stop_loss: null,
      take_profit: null,
      valid: false,
    }
    const view = mapChartPayloadToView(payload)
    expect(view.markers.every((m) => m.shape !== 'arrowUp' && m.shape !== 'arrowDown')).toBe(
      true
    )
    expect(view.markers.some((m) => m.text === 'Hammer')).toBe(true)
    expect(view.priceLines.map((l) => l.kind)).toEqual([
      'current',
      'invalidation',
      'support:1h',
      'support:4h',
      'resistance:1h',
    ])
  })

  it('parses unix and ISO timestamps', () => {
    expect(toUnixSeconds(1_700_000_000)).toBe(1_700_000_000)
    expect(toUnixSeconds(1_700_000_000_000)).toBe(1_700_000_000)
    expect(toUnixSeconds('2023-11-14T22:13:20.000Z')).toBe(1_700_000_000)
  })

  it('dedupes patterns and groups multiple hits on one candle', () => {
    const payload = samplePayload()
    payload.active_patterns = [
      {
        time: 1_700_000_900,
        name: 'cdl_hammer',
        label: 'Hammer',
        direction: 'bullish',
        timeframe: '15m',
        kind: 'candlestick',
      },
      {
        time: 1_700_000_900,
        name: 'cdl_bull_engulfing',
        label: 'Bull Engulfing',
        direction: 'bullish',
        timeframe: '15m',
        kind: 'candlestick',
      },
      {
        time: 1_700_000_900,
        name: 'cdl_hammer',
        label: 'Hammer',
        direction: 'bullish',
        timeframe: '15m',
        kind: 'candlestick',
      },
    ]
    const view = mapChartPayloadToView(payload)
    const onSecondCandle = view.markers.filter((m) => m.time === 1_700_000_900)
    expect(onSecondCandle.some((m) => m.text === '+2')).toBe(true)
    expect(patternsForDisplay(payload.active_patterns)).toHaveLength(2)
  })

  it('uses distinct zone styling per structure timeframe', () => {
    const view = mapChartPayloadToView(samplePayload())
    const support4h = view.zones.find(
      (z) => z.kind === 'support' && z.timeframe === '4h'
    )
    const support1h = view.zones.find(
      (z) => z.kind === 'support' && z.timeframe === '1h'
    )
    expect(support4h?.color).not.toBe(support1h?.color)
    expect(support4h?.borderColor).toBeDefined()
  })

  it('finds the candle that contains a decision close', () => {
    const candles = samplePayload().candles
    // Mid-bar decision
    expect(candleTimeForDecision(candles, 1_700_000_900 + 60, '15m')).toBe(
      1_700_000_900
    )
    // Exact bar close maps to that bar's open, not the next open
    expect(candleTimeForDecision(candles, 1_700_000_900 + 900, '15m')).toBe(
      1_700_000_900
    )
  })

  it('keeps only the selected timeframe patterns on 1h and 4h charts', () => {
    const hourOpen = 1_700_000_000
    const payload = samplePayload()
    payload.timeframe = '1h'
    payload.candles = [
      { time: hourOpen, open: 100, high: 104, low: 99, close: 102 },
      { time: hourOpen + 3600, open: 102, high: 105, low: 101, close: 103 },
    ]
    payload.volume = [
      { time: hourOpen, value: 10 },
      { time: hourOpen + 3600, value: 12 },
    ]
    payload.active_patterns = [
      {
        time: hourOpen + 900,
        name: 'cdl_hammer',
        label: 'Hammer',
        direction: 'bullish',
        timeframe: '5m',
        kind: 'candlestick',
      },
      {
        time: hourOpen,
        name: 'cdl_morning_star',
        label: 'Morning Star',
        direction: 'bullish',
        timeframe: '1h',
        kind: 'candlestick',
      },
      {
        time: hourOpen,
        name: 'chp_asc_triangle',
        label: 'Asc Triangle',
        direction: 'bullish',
        timeframe: '1h',
        kind: 'chart',
      },
      {
        time: hourOpen,
        name: 'chp_desc_triangle',
        label: 'Desc Triangle',
        direction: 'bearish',
        timeframe: '4h',
        kind: 'chart',
      },
    ]

    const view = mapChartPayloadToView(payload)
    expect(view.patterns.map((p) => p.name).sort()).toEqual([
      'cdl_morning_star',
      'chp_asc_triangle',
    ])
    expect(view.markers.some((m) => m.text === 'Hammer')).toBe(false)
    expect(view.markers.some((m) => m.text === 'Desc Triangle')).toBe(false)
    expect(view.markers.some((m) => m.text === '+2' || m.text === 'Morning Star')).toBe(
      true
    )

    payload.timeframe = '4h'
    payload.candles = [
      { time: hourOpen - 7200, open: 95, high: 106, low: 94, close: 103 },
    ]
    payload.volume = [{ time: hourOpen - 7200, value: 40 }]
    const fourHour = mapChartPayloadToView(payload)
    expect(fourHour.patterns).toHaveLength(1)
    expect(fourHour.patterns[0].name).toBe('chp_desc_triangle')
    expect(fourHour.markers.some((m) => m.text === 'Desc Triangle')).toBe(true)
  })

  it('snaps 1h and 4h pattern times onto the containing candle', () => {
    const hourOpen = 1_700_000_000
    const fourHourOpen = hourOpen - 7200
    const hourCandles = [
      { time: hourOpen, open: 100, high: 101, low: 99, close: 100.5 },
      { time: hourOpen + 3600, open: 100.5, high: 102, low: 100, close: 101 },
    ]
    expect(candleTimeForPattern(hourCandles, hourOpen + 900, '1h')).toBe(hourOpen)
    expect(
      candleTimeForPattern(
        [{ time: fourHourOpen, open: 90, high: 110, low: 88, close: 100 }],
        hourOpen,
        '4h'
      )
    ).toBe(fourHourOpen)
  })
})
