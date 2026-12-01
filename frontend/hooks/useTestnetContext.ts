'use client'

import { useMemo } from 'react'
import type { HealthStatus } from '@/types'

export interface TestnetContext {
  isTestnet: boolean
  environmentLabel: string
  tradingReady: boolean | null
  dataSourceLabel: string
  /** False when Delta testnet is unreachable or trading_ready is false */
  testnetConnected: boolean
}

export function useTestnetContext(health?: HealthStatus | null): TestnetContext {
  return useMemo(() => {
    const mode = health?.trading_mode?.toLowerCase()
    const env = health?.delta_environment?.toLowerCase()
    const isTestnet = mode === 'testnet' || env === 'testnet' || env === 'india_testnet'

    const environmentLabel = isTestnet
      ? 'Delta testnet'
      : health?.trading_mode
        ? `${health.trading_mode} trading`
        : 'Trading'

    const deltaSvc = health?.services?.delta_exchange
    const deltaDetails =
      deltaSvc && typeof deltaSvc === 'object'
        ? (deltaSvc as { details?: Record<string, unknown> }).details
        : undefined
    const privateApiUp =
      deltaDetails &&
      typeof deltaDetails === 'object' &&
      (deltaDetails.exchange_connected === true ||
        deltaDetails.private_api_status === 'up')
    const deltaStatus =
      deltaSvc && typeof deltaSvc === 'object' && 'status' in deltaSvc
        ? String((deltaSvc as { status?: string }).status).toLowerCase()
        : 'unknown'

    const tradingReady =
      typeof health?.trading_ready === 'boolean' ? health.trading_ready : null
    const testnetConnected =
      !isTestnet || (privateApiUp === true && deltaStatus !== 'down')

    return {
      isTestnet,
      environmentLabel,
      tradingReady,
      dataSourceLabel: isTestnet ? 'Delta testnet account' : 'Trading account',
      testnetConnected,
    }
  }, [
    health?.trading_mode,
    health?.delta_environment,
    health?.trading_ready,
    health?.services,
  ])
}
