import { OWNER_SOURCE_JPEG_MAX_BYTES, validateRawJpegBytes } from '../../api/ownerManagement.ts'

export const SOURCE_JPEG_MAX_EDGE = 4096
export const SOURCE_JPEG_MAX_PIXELS = 12_000_000
export const SOURCE_JPEG_MAX_BYTES = OWNER_SOURCE_JPEG_MAX_BYTES

export type ExifOrientation = 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8

export interface SourceJpegLimits {
  readonly maxEdge: number
  readonly maxPixels: number
  readonly maxBytes: number
}

export const DEFAULT_SOURCE_JPEG_LIMITS: SourceJpegLimits = Object.freeze({
  maxEdge: SOURCE_JPEG_MAX_EDGE,
  maxPixels: SOURCE_JPEG_MAX_PIXELS,
  maxBytes: SOURCE_JPEG_MAX_BYTES,
})

export interface NormalizedDimensions {
  readonly rawWidth: number
  readonly rawHeight: number
  readonly orientation: ExifOrientation
  readonly orientedWidth: number
  readonly orientedHeight: number
  readonly targetWidth: number
  readonly targetHeight: number
  readonly scale: number
  readonly wasResized: boolean
}

export interface PreparedSourceJpeg {
  readonly bytes: Uint8Array
  readonly byteLength: number
  readonly width: number
  readonly height: number
  readonly appliedOrientation: ExifOrientation
  /** Optional cache temp file URI created during native conversion; cleaned up on completion/dispose. */
  readonly tempFileUri?: string | null
  readonly cleanupTempFile?: () => Promise<void>
}

export interface ImageEncodeInput {
  readonly rawBytes: Uint8Array
  readonly mimeHint?: string | null
  readonly orientation: ExifOrientation
  readonly targetWidth: number
  readonly targetHeight: number
  readonly quality: number
  readonly signal?: AbortSignal
}

export type ImageEncodeOutput =
  | Uint8Array
  | { readonly bytes: Uint8Array; readonly tempFileUri?: string | null }

export interface ImageRasterAdapter {
  inspect(
    rawBytes: Uint8Array,
    mimeHint?: string | null,
    options?: { limits?: SourceJpegLimits; signal?: AbortSignal },
  ): Promise<{
    width: number
    height: number
    orientation: ExifOrientation
    alreadyOrientedByDecoder?: boolean
    /** Set true when decoder auto-orientation cannot be proven for EXIF 2..8 / square images. */
    orientationAmbiguous?: boolean
  }>
  encodeJpeg(input: ImageEncodeInput): Promise<ImageEncodeOutput>
  cleanupTempFile?: (uri: string) => Promise<void> | void
}

export type SourceJpegNormalizationResult =
  | { ok: true; prepared: PreparedSourceJpeg }
  | {
      ok: false
      code:
        | 'EMPTY'
        | 'CANCELLED'
        | 'AMBIGUOUS_EXIF_ORIENTATION'
        | 'DECODE_FAILED'
        | 'CONVERTER_UNAVAILABLE'
        | 'TOO_LARGE_AFTER_CONVERSION'
        | 'INVALID_CONVERTED_JPEG'
      message: string
    }

function isValidOrientation(value: number): value is ExifOrientation {
  return Number.isInteger(value) && value >= 1 && value <= 8
}

/**
 * Reads the EXIF Orientation tag (0x0112, values 1..8) from a JPEG APP1 segment.
 * Returns 1 when absent, non-JPEG, or malformed.
 */
export function parseJpegExifOrientation(bytes: Uint8Array): ExifOrientation {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength < 12) return 1
  if (bytes[0] !== 0xFF || bytes[1] !== 0xD8) return 1

  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  let offset = 2
  while (offset + 4 <= bytes.byteLength) {
    if (bytes[offset] !== 0xFF) break
    let marker = bytes[offset + 1]!
    offset += 2
    while (marker === 0xFF && offset < bytes.byteLength) {
      marker = bytes[offset++]!
    }
    if (marker === 0xD9 || marker === 0xDA) break // EOI or SOS
    if (marker >= 0xD0 && marker <= 0xD8) continue
    if (offset + 2 > bytes.byteLength) break
    const segmentLength = view.getUint16(offset, false)
    if (segmentLength < 2 || offset + segmentLength > bytes.byteLength) break

    if (marker === 0xE1 && segmentLength >= 16) {
      const exifStart = offset + 2
      // "Exif\0\0"
      if (
        bytes[exifStart] === 0x45
        && bytes[exifStart + 1] === 0x78
        && bytes[exifStart + 2] === 0x69
        && bytes[exifStart + 3] === 0x66
        && bytes[exifStart + 4] === 0x00
        && bytes[exifStart + 5] === 0x00
      ) {
        const tiffStart = exifStart + 6
        const tiffEnd = offset + segmentLength
        if (tiffStart + 8 <= tiffEnd) {
          const byteOrder = view.getUint16(tiffStart, false)
          const littleEndian = byteOrder === 0x4949 ? true : byteOrder === 0x4D4D ? false : null
          if (littleEndian !== null && view.getUint16(tiffStart + 2, littleEndian) === 42) {
            const firstIfdOffset = view.getUint32(tiffStart + 4, littleEndian)
            const ifdStart = tiffStart + firstIfdOffset
            if (firstIfdOffset >= 8 && ifdStart + 2 <= tiffEnd) {
              const entryCount = view.getUint16(ifdStart, littleEndian)
              for (let i = 0; i < entryCount; i += 1) {
                const entryOffset = ifdStart + 2 + i * 12
                if (entryOffset + 12 > tiffEnd) break
                const tag = view.getUint16(entryOffset, littleEndian)
                if (tag === 0x0112) {
                  const type = view.getUint16(entryOffset + 2, littleEndian)
                  const count = view.getUint32(entryOffset + 4, littleEndian)
                  if (type === 3 && count === 1) {
                    const value = view.getUint16(entryOffset + 8, littleEndian)
                    return isValidOrientation(value) ? value : 1
                  }
                  return 1
                }
              }
            }
          }
        }
      }
    }
    offset += segmentLength
  }
  return 1
}

/**
 * Reads encoded JPEG raster width and height from SOF0/SOF1/SOF2/SOF3 markers.
 */
export function parseJpegDimensions(bytes: Uint8Array): { width: number; height: number } | null {
  if (!(bytes instanceof Uint8Array) || bytes.byteLength < 11) return null
  if (bytes[0] !== 0xFF || bytes[1] !== 0xD8) return null

  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength)
  let offset = 2
  while (offset + 4 <= bytes.byteLength) {
    if (bytes[offset] !== 0xFF) break
    let marker = bytes[offset + 1]!
    offset += 2
    while (marker === 0xFF && offset < bytes.byteLength) {
      marker = bytes[offset++]!
    }
    if (marker === 0xD9 || marker === 0xDA) break
    if (marker >= 0xD0 && marker <= 0xD8) continue
    if (offset + 2 > bytes.byteLength) break
    const segmentLength = view.getUint16(offset, false)
    if (segmentLength < 2 || offset + segmentLength > bytes.byteLength) break

    // SOF0..SOF3, SOF5..SOF7, SOF9..SOF11, SOF13..SOF15
    const isSof = (marker >= 0xC0 && marker <= 0xC3)
      || (marker >= 0xC5 && marker <= 0xC7)
      || (marker >= 0xC9 && marker <= 0xCB)
      || (marker >= 0xCD && marker <= 0xCF)
    if (isSof && segmentLength >= 7) {
      const height = view.getUint16(offset + 3, false)
      const width = view.getUint16(offset + 5, false)
      if (width > 0 && height > 0) return { width, height }
      return null
    }
    offset += segmentLength
  }
  return null
}

/**
 * Computes upright target dimensions after applying EXIF orientation:
 * - Preserves aspect ratio
 * - NEVER upscales (targetWidth <= orientedWidth && targetHeight <= orientedHeight)
 * - Enforces max edge <= 4096px AND total pixels <= 12,000,000 (12MP)
 */
export function computeNormalizedJpegDimensions(
  rawWidth: number,
  rawHeight: number,
  orientation: ExifOrientation = 1,
  limits: SourceJpegLimits = DEFAULT_SOURCE_JPEG_LIMITS,
): NormalizedDimensions {
  if (!Number.isInteger(rawWidth) || rawWidth <= 0 || !Number.isInteger(rawHeight) || rawHeight <= 0) {
    throw new TypeError('Image dimensions must be positive integers.')
  }
  if (!isValidOrientation(orientation)) {
    throw new TypeError('EXIF orientation must be an integer between 1 and 8.')
  }
  const swapsAxes = orientation >= 5 && orientation <= 8
  const orientedWidth = swapsAxes ? rawHeight : rawWidth
  const orientedHeight = swapsAxes ? rawWidth : rawHeight

  const edgeScale = Math.min(1, limits.maxEdge / orientedWidth, limits.maxEdge / orientedHeight)
  const pixelScale = Math.min(1, Math.sqrt(limits.maxPixels / (orientedWidth * orientedHeight)))
  const scale = Math.min(1, edgeScale, pixelScale)

  let targetWidth = Math.min(orientedWidth, limits.maxEdge, Math.max(1, Math.floor(orientedWidth * scale)))
  let targetHeight = Math.min(orientedHeight, limits.maxEdge, Math.max(1, Math.floor(orientedHeight * scale)))

  // Guard rounding boundaries so targetWidth * targetHeight NEVER exceeds 12MP.
  while (targetWidth * targetHeight > limits.maxPixels && (targetWidth > 1 || targetHeight > 1)) {
    if (targetWidth >= targetHeight && targetWidth > 1) {
      targetWidth -= 1
    } else if (targetHeight > 1) {
      targetHeight -= 1
    }
  }

  return {
    rawWidth,
    rawHeight,
    orientation,
    orientedWidth,
    orientedHeight,
    targetWidth,
    targetHeight,
    scale,
    wasResized: targetWidth < orientedWidth || targetHeight < orientedHeight,
  }
}

/**
 * Applies the Canvas 2D transform matrix for EXIF orientation 1..8 when the
 * browser/decoder did not already orient the decoded bitmap.
 */
export function applyCanvasExifTransform(
  ctx: { transform(a: number, b: number, c: number, d: number, e: number, f: number): void },
  orientation: ExifOrientation,
  targetWidth: number,
  targetHeight: number,
) {
  switch (orientation) {
    case 2: ctx.transform(-1, 0, 0, 1, targetWidth, 0); break
    case 3: ctx.transform(-1, 0, 0, -1, targetWidth, targetHeight); break
    case 4: ctx.transform(1, 0, 0, -1, 0, targetHeight); break
    case 5: ctx.transform(0, 1, 1, 0, 0, 0); break
    case 6: ctx.transform(0, 1, -1, 0, targetWidth, 0); break
    case 7: ctx.transform(0, -1, -1, 0, targetWidth, targetHeight); break
    case 8: ctx.transform(0, -1, 1, 0, 0, targetHeight); break
    default: break
  }
}

export function createWebCanvasRasterAdapter(): ImageRasterAdapter | null {
  const hasDocumentCanvas = typeof document !== 'undefined' && typeof document.createElement === 'function'
  if (!hasDocumentCanvas) return null

  const loadBitmapOrElement = async (rawBytes: Uint8Array, mimeHint?: string | null) => {
    const mime = mimeHint?.split(';', 1)[0]?.trim().toLowerCase() || 'image/jpeg'
    const copy = new Uint8Array(rawBytes)
    const blob = new Blob([copy], { type: mime })

    if (typeof createImageBitmap === 'function') {
      try {
        const bitmap = await createImageBitmap(blob, { imageOrientation: 'from-image' })
        return {
          width: bitmap.width,
          height: bitmap.height,
          alreadyOriented: true,
          draw(ctx: CanvasRenderingContext2D, drawW: number, drawH: number) {
            ctx.drawImage(bitmap, 0, 0, drawW, drawH)
          },
          close() { bitmap.close() },
        }
      } catch {
        // Fallback to HTMLImageElement below
      }
    }

    if (typeof Image === 'undefined' || typeof URL.createObjectURL !== 'function') {
      throw new Error('Image decoder unavailable')
    }
    const objectUrl = URL.createObjectURL(blob)
    try {
      const img = await new Promise<HTMLImageElement>((resolve, reject) => {
        const el = new Image()
        el.onload = () => resolve(el)
        el.onerror = () => reject(new Error('Image decode failed'))
        el.src = objectUrl
      })
      const browserAutoOrientsImg = typeof CSS !== 'undefined'
        && typeof CSS.supports === 'function'
        && CSS.supports('image-orientation', 'from-image')
      return {
        width: img.naturalWidth,
        height: img.naturalHeight,
        alreadyOriented: browserAutoOrientsImg,
        draw(ctx: CanvasRenderingContext2D, drawW: number, drawH: number) {
          ctx.drawImage(img, 0, 0, drawW, drawH)
        },
        close() {},
      }
    } finally {
      URL.revokeObjectURL(objectUrl)
    }
  }

  return {
    async inspect(rawBytes, mimeHint) {
      const exifOrientation = parseJpegExifOrientation(rawBytes)
      const loaded = await loadBitmapOrElement(rawBytes, mimeHint)
      try {
        // When createImageBitmap uses imageOrientation:'from-image', bitmap.width/height
        // are already upright, so orientation is already applied (effective orientation 1).
        return {
          width: loaded.width,
          height: loaded.height,
          orientation: loaded.alreadyOriented ? 1 : exifOrientation,
          alreadyOrientedByDecoder: loaded.alreadyOriented,
        }
      } finally {
        loaded.close()
      }
    },
    async encodeJpeg({ rawBytes, mimeHint, orientation, targetWidth, targetHeight, quality }) {
      const loaded = await loadBitmapOrElement(rawBytes, mimeHint)
      try {
        const canvas = document.createElement('canvas')
        canvas.width = targetWidth
        canvas.height = targetHeight
        const ctx = canvas.getContext('2d')
        if (!ctx) throw new Error('Canvas 2D context unavailable')

        ctx.save()
        if (!loaded.alreadyOriented && orientation !== 1) {
          applyCanvasExifTransform(ctx, orientation, targetWidth, targetHeight)
          const swapped = orientation >= 5 && orientation <= 8
          loaded.draw(ctx, swapped ? targetHeight : targetWidth, swapped ? targetWidth : targetHeight)
        } else {
          loaded.draw(ctx, targetWidth, targetHeight)
        }
        ctx.restore()

        const jpegBlob = await new Promise<Blob>((resolve, reject) => {
          canvas.toBlob(
            (out) => (out ? resolve(out) : reject(new Error('JPEG encoding failed'))),
            'image/jpeg',
            quality,
          )
        })
        return new Uint8Array(await jpegBlob.arrayBuffer())
      } finally {
        loaded.close()
      }
    },
  }
}

const PRIMARY_QUALITY_LADDER = [0.92, 0.85, 0.78, 0.70, 0.60, 0.50] as const
const DOWNSCALE_QUALITY_LADDER = [0.82, 0.72, 0.60] as const

/**
 * Normalizes a picked image into a compliant raw JPEG:
 * - Applies EXIF orientation (1..8) into upright raster pixels
 * - Preserves aspect ratio & NEVER upscales
 * - Enforces max edge <= 4096px, total pixels <= 12MP, byte size <= 10MiB
 * - Never computes or attaches a client SHA-256 as authoritative
 */
export async function normalizePickedImageToJpeg(
  rawBytes: Uint8Array,
  options: {
    mimeHint?: string | null
    exifHintOrientation?: number | null
    limits?: SourceJpegLimits
    adapter?: ImageRasterAdapter | null
    signal?: AbortSignal
  } = {},
): Promise<SourceJpegNormalizationResult> {
  const limits = options.limits ?? DEFAULT_SOURCE_JPEG_LIMITS
  const signal = options.signal
  if (signal?.aborted) {
    return { ok: false, code: 'CANCELLED', message: '사진 변환이 취소되었습니다.' }
  }
  if (!(rawBytes instanceof Uint8Array) || rawBytes.byteLength < 4) {
    return { ok: false, code: 'EMPTY', message: '유효한 사진 파일을 선택해 주세요.' }
  }

  const parsedExif = parseJpegExifOrientation(rawBytes)
  const hintOrientation = options.exifHintOrientation && isValidOrientation(options.exifHintOrientation)
    ? options.exifHintOrientation
    : 1
  const detectedOrientation: ExifOrientation = parsedExif !== 1 ? parsedExif : hintOrientation

  const adapter = options.adapter !== undefined ? options.adapter : createWebCanvasRasterAdapter()

  // Fast-path / no-adapter fallback: if no raster converter is available (e.g. native without
  // native manipulator), allow pass-through ONLY when the picked file is ALREADY a valid upright
  // raw JPEG within 4096px, 12MP, and 10MiB. Otherwise fail closed!
  if (!adapter) {
    const rawCheck = validateRawJpegBytes(rawBytes, options.mimeHint)
    const sof = parseJpegDimensions(rawBytes)
    if (
      rawCheck.ok
      && detectedOrientation === 1
      && sof !== null
      && sof.width <= limits.maxEdge
      && sof.height <= limits.maxEdge
      && sof.width * sof.height <= limits.maxPixels
      && rawBytes.byteLength <= limits.maxBytes
    ) {
      const preserved = new Uint8Array(rawBytes)
      return {
        ok: true,
        prepared: {
          bytes: preserved,
          byteLength: preserved.byteLength,
          width: sof.width,
          height: sof.height,
          appliedOrientation: 1,
        },
      }
    }
    return {
      ok: false,
      code: 'CONVERTER_UNAVAILABLE',
      message: '이 기기 환경에서는 EXIF 회전·리사이즈 또는 비-JPEG 변환기를 사용할 수 없습니다. 4096px·12MP·10MiB 이하의 정방향 원본 JPEG 파일을 선택하거나 웹 환경에서 변환해 주세요.',
    }
  }

  let inspected: Awaited<ReturnType<ImageRasterAdapter['inspect']>>
  try {
    inspected = await adapter.inspect(rawBytes, options.mimeHint, { limits, signal })
  } catch {
    if (signal?.aborted) {
      return { ok: false, code: 'CANCELLED', message: '사진 변환이 취소되었습니다.' }
    }
    return { ok: false, code: 'DECODE_FAILED', message: '선택한 사진을 해석하지 못했습니다. 다른 사진을 선택해 주세요.' }
  }

  if (signal?.aborted) {
    return { ok: false, code: 'CANCELLED', message: '사진 변환이 취소되었습니다.' }
  }

  if (inspected.orientationAmbiguous) {
    return {
      ok: false,
      code: 'AMBIGUOUS_EXIF_ORIENTATION',
      message: '이 기기 디코더의 EXIF 방향 자동 보정 여부를 확인할 수 없어 안전을 위해 업로드를 차단했습니다. 정방향 사진을 선택하거나 지원 환경에서 다시 시도해 주세요.',
    }
  }

  const effectiveOrientation: ExifOrientation = inspected.alreadyOrientedByDecoder
    ? 1
    : (isValidOrientation(inspected.orientation) ? inspected.orientation : detectedOrientation)

  let dims: NormalizedDimensions
  try {
    dims = computeNormalizedJpegDimensions(inspected.width, inspected.height, effectiveOrientation, limits)
  } catch {
    return { ok: false, code: 'DECODE_FAILED', message: '사진 해상도 정보를 확인할 수 없습니다.' }
  }

  const cleanupUri = async (uri: string | null | undefined) => {
    if (!uri || !adapter.cleanupTempFile) return
    try {
      await adapter.cleanupTempFile(uri)
    } catch {
      // Best-effort temp file cleanup
    }
  }

  const tryEncode = async (
    width: number,
    height: number,
    quality: number,
  ): Promise<{ bytes: Uint8Array; width: number; height: number; tempFileUri: string | null } | 'cancelled' | null> => {
    if (signal?.aborted) return 'cancelled'
    const rawOutput = await adapter.encodeJpeg({
      rawBytes,
      mimeHint: options.mimeHint,
      orientation: effectiveOrientation,
      targetWidth: width,
      targetHeight: height,
      quality,
      signal,
    })
    const encoded = rawOutput instanceof Uint8Array ? rawOutput : rawOutput.bytes
    const tempFileUri = rawOutput instanceof Uint8Array ? null : (rawOutput.tempFileUri ?? null)

    if (signal?.aborted) {
      await cleanupUri(tempFileUri)
      return 'cancelled'
    }

    // Strict post-conversion Fail-Closed verification:
    // 1. Valid raw JPEG header (FF D8 FF) and <= 10MiB
    const check = validateRawJpegBytes(encoded, 'image/jpeg')
    if (!check.ok || encoded.byteLength > limits.maxBytes) {
      await cleanupUri(tempFileUri)
      return null
    }
    // 2. Real JPEG SOF dimensions MUST be present and satisfy: no upscale, <= 4096px, <= 12MP
    const encodedSof = parseJpegDimensions(encoded)
    if (
      !encodedSof
      || encodedSof.width > dims.orientedWidth
      || encodedSof.height > dims.orientedHeight
      || encodedSof.width > limits.maxEdge
      || encodedSof.height > limits.maxEdge
      || encodedSof.width * encodedSof.height > limits.maxPixels
    ) {
      await cleanupUri(tempFileUri)
      return null
    }
    // 3. Output JPEG MUST NOT retain non-upright EXIF orientation (must be orientation 1)
    if (parseJpegExifOrientation(encoded) !== 1) {
      await cleanupUri(tempFileUri)
      return null
    }
    return {
      bytes: new Uint8Array(encoded),
      width: encodedSof.width,
      height: encodedSof.height,
      tempFileUri,
    }
  }

  const toPrepared = (accepted: { bytes: Uint8Array; width: number; height: number; tempFileUri: string | null }): PreparedSourceJpeg => {
    let cleaned = false
    const tempFileUri = accepted.tempFileUri
    return {
      bytes: accepted.bytes,
      byteLength: accepted.bytes.byteLength,
      width: accepted.width,
      height: accepted.height,
      appliedOrientation: detectedOrientation,
      tempFileUri,
      cleanupTempFile: tempFileUri
        ? async () => {
            if (cleaned) return
            cleaned = true
            await cleanupUri(tempFileUri)
          }
        : undefined,
    }
  }

  try {
    for (const quality of PRIMARY_QUALITY_LADDER) {
      const candidate = await tryEncode(dims.targetWidth, dims.targetHeight, quality)
      if (candidate === 'cancelled') {
        return { ok: false, code: 'CANCELLED', message: '사진 변환이 취소되었습니다.' }
      }
      if (candidate) {
        return { ok: true, prepared: toPrepared(candidate) }
      }
    }

    // If still over 10MiB at target dimensions, progressively downscale while preserving aspect ratio (never upscaling).
    let curW = dims.targetWidth
    let curH = dims.targetHeight
    for (let step = 0; step < 4; step += 1) {
      curW = Math.max(1, Math.floor(curW * 0.85))
      curH = Math.max(1, Math.floor(curH * 0.85))
      for (const quality of DOWNSCALE_QUALITY_LADDER) {
        const candidate = await tryEncode(curW, curH, quality)
        if (candidate === 'cancelled') {
          return { ok: false, code: 'CANCELLED', message: '사진 변환이 취소되었습니다.' }
        }
        if (candidate) {
          return { ok: true, prepared: toPrepared(candidate) }
        }
      }
    }
  } catch {
    if (signal?.aborted) {
      return { ok: false, code: 'CANCELLED', message: '사진 변환이 취소되었습니다.' }
    }
    return { ok: false, code: 'INVALID_CONVERTED_JPEG', message: 'JPEG 변환 중 오류가 발생했습니다. 다시 시도해 주세요.' }
  }

  return {
    ok: false,
    code: 'TOO_LARGE_AFTER_CONVERSION',
    message: '사진을 10MiB 이하 JPEG로 변환하지 못했습니다. 다른 사진을 선택해 주세요.',
  }
}
