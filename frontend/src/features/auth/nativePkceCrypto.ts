import * as ExpoCrypto from 'expo-crypto'

// Supabase's PKCE helper can fall back to plain when SubtleCrypto is unavailable.
// Install only the missing Web Crypto primitives on native; never use Math.random.
export function ensureNativePkceCrypto(): boolean {
  try {
    if (!globalThis.crypto) Object.defineProperty(globalThis, 'crypto', { value: {}, configurable: true })
    const crypto = globalThis.crypto
    if (typeof crypto.getRandomValues !== 'function') {
      Object.defineProperty(crypto, 'getRandomValues', { value: ExpoCrypto.getRandomValues, configurable: true })
    }
    if (!crypto.subtle) Object.defineProperty(crypto, 'subtle', { value: {}, configurable: true })
    if (typeof crypto.subtle.digest !== 'function') {
      Object.defineProperty(crypto.subtle, 'digest', {
        value: async (algorithm: string | { name: string }, data: ArrayBuffer | ArrayBufferView) => {
          if ((typeof algorithm === 'string' ? algorithm : algorithm.name).toUpperCase() !== 'SHA-256') throw new Error('Unsupported digest')
          const bytes = ArrayBuffer.isView(data)
            ? new Uint8Array(data.buffer, data.byteOffset, data.byteLength)
            : new Uint8Array(data)
          return ExpoCrypto.digest(ExpoCrypto.CryptoDigestAlgorithm.SHA256, new Uint8Array(bytes))
        }, configurable: true,
      })
    }
    return typeof crypto.getRandomValues === 'function' && typeof crypto.subtle.digest === 'function'
  } catch { return false }
}
