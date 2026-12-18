import type {
  Action,
  FlipType,
  ImageManipulator as ExpoImageManipulatorType,
  ImageManipulatorContext,
  ImageRef,
  ImageResult,
  SaveFormat,
  SaveOptions,
} from 'expo-image-manipulator'
import {
  DEFAULT_SOURCE_JPEG_LIMITS,
  parseJpegDimensions,
  parseJpegExifOrientation,
  type ExifOrientation,
  type ImageRasterAdapter,
} from './sourceJpegNormalizer.ts'

export type DecoderOrientationPolicy = 'native-auto' | 'manual' | 'unknown'

export type NativeTransformAction =
  | { rotate: 90 | 180 | 270 }
  | { flip: 'horizontal' | 'vertical' }

export type TempFileCleaner = (uri: string) => Promise<void> | void
export type UriByteReader = (uri: string) => Promise<Uint8Array>

export interface ExpoImageManipulatorLike {
  ImageManipulator?: Pick<typeof ExpoImageManipulatorType, 'manipulate'>
  manipulateAsync?: (uri: string, actions?: Action[], saveOptions?: SaveOptions) => Promise<ImageResult>
  SaveFormat?: { JPEG: SaveFormat.JPEG | 'jpeg' }
  FlipType?: { Horizontal: FlipType.Horizontal | 'horizontal'; Vertical: FlipType.Vertical | 'vertical' }
}

/**
 * Exact EXIF Orientation 1..8 -> upright transform actions (clockwise rotation + flip).
 * - 1: normal
 * - 2: flip horizontal
 * - 3: rotate 180
 * - 4: flip vertical
 * - 5: transpose (rotate 90 CW + flip horizontal)
 * - 6: rotate 90 CW
 * - 7: transverse (rotate 270 CW + flip horizontal)
 * - 8: rotate 270 CW
 */
export function exifOrientationToManipulatorActions(orientation: ExifOrientation): readonly NativeTransformAction[] {
  switch (orientation) {
    case 1: return []
    case 2: return [{ flip: 'horizontal' }]
    case 3: return [{ rotate: 180 }]
    case 4: return [{ flip: 'vertical' }]
    case 5: return [{ rotate: 90 }, { flip: 'horizontal' }]
    case 6: return [{ rotate: 90 }]
    case 7: return [{ rotate: 270 }, { flip: 'horizontal' }]
    case 8: return [{ rotate: 270 }]
  }
}

async function defaultReadUriBytes(uri: string): Promise<Uint8Array> {
  const response = await fetch(uri)
  if (!response.ok) {
    throw new Error('변환된 JPEG 임시 파일을 읽지 못했습니다.')
  }
  return new Uint8Array(await response.arrayBuffer())
}

/**
 * Best-effort temp file cleanup for Blob URLs and local cache files created by
 * `expo-image-manipulator`. Safe no-op if the host lacks a native FileSystem module.
 */
export function createDefaultTempFileCleaner(): TempFileCleaner {
  return async (uri: string) => {
    if (!uri) return
    if (uri.startsWith('blob:')) {
      if (typeof URL !== 'undefined' && typeof URL.revokeObjectURL === 'function') {
        URL.revokeObjectURL(uri)
      }
      return
    }
    if (!uri.startsWith('file://')) return
    try {
      const expoCore = await import('expo-modules-core')
      const fsMod = (expoCore.requireOptionalNativeModule?.('FileSystem')
        ?? expoCore.requireOptionalNativeModule?.('ExponentFileSystem')) as
        | {
            deleteAsync?: (fileUri: string, options?: { idempotent?: boolean }) => Promise<void>
            File?: new (fileUri: string) => { delete?: () => void }
          }
        | null
      if (typeof fsMod?.deleteAsync === 'function') {
        await fsMod.deleteAsync(uri, { idempotent: true })
        return
      }
      if (typeof fsMod?.File === 'function') {
        new fsMod.File(uri).delete?.()
      }
    } catch {
      // Cache directory temp file cleanup is best-effort when FileSystem native module is absent.
    }
  }
}

async function loadExpoImageManipulatorModule(): Promise<ExpoImageManipulatorLike | null> {
  try {
    const mod = await import('expo-image-manipulator')
    return mod as unknown as ExpoImageManipulatorLike
  } catch {
    return null
  }
}

function safeRelease(handle: { release?: () => void } | null | undefined) {
  try {
    handle?.release?.()
  } catch {
    // Ignore double-release
  }
}

/**
 * Native Android/iOS `ImageRasterAdapter` backed by `expo-image-manipulator`.
 * - Detects whether the native loader already baked EXIF orientation (iOS UIImage / Android Glide)
 *   to prevent double rotation, while applying `exifOrientationToManipulatorActions` for EXIF 1..8
 *   whenever the loader returns un-oriented pixels.
 * - Preserves aspect ratio and NEVER upscales (omits resize when already within target bounds).
 * - Releases native `ImageManipulatorContext` / `ImageRef` handles in `finally`.
 * - Returns `{ bytes, tempFileUri }` so rejected ladder outputs are deleted immediately and the
 *   final winning temp file is cleaned up on upload completion, account switch, or unmount.
 */
export function createExpoImageManipulatorAdapter(
  sourceUri: string,
  options: {
    module?: ExpoImageManipulatorLike | null
    readBytes?: UriByteReader
    cleanupTempFile?: TempFileCleaner
    /**
     * Explicit decoder EXIF orientation contract:
     * - `'native-auto'` (default for verified Expo iOS UIImage / Android Glide loaders):
     *   decoder already bakes EXIF 1..8 into upright pixels -> apply 0 extra rotate/flip
     *   (prevents double-rotation/double-flip on EXIF 2, 3, 4 and square images), while still
     *   sanity-checking non-square EXIF 5..8 aspect orientation.
     * - `'manual'`: decoder returns raw un-oriented pixels -> apply explicit EXIF 1..8 actions.
     * - `'unknown'`: Fail-Closed when EXIF !== 1 and aspect cannot prove orientation (EXIF 2, 3, 4
     *   or square 5..8).
     */
    decoderOrientationPolicy?: DecoderOrientationPolicy
    /** Legacy boolean alias: true -> 'native-auto', false -> 'manual'. */
    decoderAutoOrientsExif?: boolean
  } = {},
): ImageRasterAdapter {
  const readBytes = options.readBytes ?? defaultReadUriBytes
  const cleanupTempFile = options.cleanupTempFile ?? createDefaultTempFileCleaner()
  const policy: DecoderOrientationPolicy = options.decoderOrientationPolicy
    ?? (options.decoderAutoOrientsExif === false ? 'manual' : 'native-auto')
  let cachedModule: ExpoImageManipulatorLike | null | undefined = options.module
  let inspectedRawDims: { width: number; height: number; alreadyOriented: boolean; maxEdge: number } | null = null

  const getModule = async (): Promise<ExpoImageManipulatorLike> => {
    if (cachedModule === undefined) {
      cachedModule = await loadExpoImageManipulatorModule()
    }
    if (!cachedModule || (!cachedModule.ImageManipulator?.manipulate && !cachedModule.manipulateAsync)) {
      throw new Error('expo-image-manipulator module unavailable')
    }
    return cachedModule
  }

  return {
    cleanupTempFile,

    async inspect(rawBytes, _mimeHint, inspectOptions) {
      if (inspectOptions?.signal?.aborted) {
        throw new Error('Image inspection aborted')
      }
      const mod = await getModule()
      const maxEdge = inspectOptions?.limits?.maxEdge ?? DEFAULT_SOURCE_JPEG_LIMITS.maxEdge
      const exifOrientation = parseJpegExifOrientation(rawBytes)
      const rawSof = parseJpegDimensions(rawBytes)

      let loadedWidth: number
      let loadedHeight: number

      if (mod.ImageManipulator?.manipulate) {
        let context: ImageManipulatorContext | null = null
        let rendered: ImageRef | null = null
        try {
          // Bound decode to maxEdge (4096) so 48MP/200MP mobile camera photos never OOM
          // while preserving aspect ratio and never upscaling.
          context = mod.ImageManipulator.manipulate(sourceUri, { maxWidth: maxEdge, maxHeight: maxEdge })
          rendered = await context.renderAsync()
          loadedWidth = rendered.width
          loadedHeight = rendered.height
        } finally {
          safeRelease(rendered)
          safeRelease(context)
        }
      } else if (mod.manipulateAsync) {
        const probe = await mod.manipulateAsync(sourceUri, [], {
          compress: 1,
          format: (mod.SaveFormat?.JPEG ?? 'jpeg') as SaveFormat,
        })
        loadedWidth = probe.width
        loadedHeight = probe.height
        if (probe.uri && probe.uri !== sourceUri) {
          await cleanupTempFile(probe.uri)
        }
      } else {
        throw new Error('expo-image-manipulator unavailable')
      }

      if (inspectOptions?.signal?.aborted) {
        throw new Error('Image inspection aborted')
      }

      if (!Number.isInteger(loadedWidth) || loadedWidth <= 0 || !Number.isInteger(loadedHeight) || loadedHeight <= 0) {
        throw new Error('Invalid decoded native image dimensions')
      }

      // Orientation decision:
      // NOTE: EXIF 2, 3, 4 and square (W === H) EXIF 5..8 do NOT change aspect direction, so
      // dimension heuristics CANNOT distinguish auto-oriented vs un-oriented decoders for those!
      // Only non-square EXIF 5..8 swaps (width > height) <-> (width < height).
      const isNonSquareSwappingExif = Boolean(
        rawSof && rawSof.width !== rawSof.height && exifOrientation >= 5 && exifOrientation <= 8,
      )
      const rawIsLandscape = rawSof ? rawSof.width > rawSof.height : false
      const loadedIsLandscape = loadedWidth > loadedHeight

      let alreadyOriented: boolean
      if (policy === 'manual') {
        alreadyOriented = false
      } else if (policy === 'unknown') {
        if (exifOrientation === 1) {
          alreadyOriented = true
        } else if (isNonSquareSwappingExif && loadedWidth !== loadedHeight) {
          // Aspect direction proves whether 5..8 swap occurred
          alreadyOriented = rawIsLandscape !== loadedIsLandscape
        } else {
          // EXIF 2, 3, 4 or square 5..8 under unknown decoder -> Fail-Closed!
          return {
            width: loadedWidth,
            height: loadedHeight,
            orientation: exifOrientation,
            alreadyOrientedByDecoder: false,
            orientationAmbiguous: true,
          }
        }
      } else {
        // 'native-auto': verified iOS/Android Glide decoder auto-orients EXIF 1..8.
        // Cross-check non-square EXIF 5..8 aspect direction in case a custom/broken loader failed to orient.
        alreadyOriented = true
        if (isNonSquareSwappingExif && loadedWidth !== loadedHeight && rawIsLandscape === loadedIsLandscape) {
          alreadyOriented = false
        }
      }

      inspectedRawDims = { width: loadedWidth, height: loadedHeight, alreadyOriented, maxEdge }
      return {
        width: loadedWidth,
        height: loadedHeight,
        orientation: alreadyOriented ? 1 : exifOrientation,
        alreadyOrientedByDecoder: alreadyOriented,
      }
    },

    async encodeJpeg({ orientation, targetWidth, targetHeight, quality, signal }) {
      if (signal?.aborted) {
        throw new Error('Image encoding aborted')
      }
      const mod = await getModule()
      const jpegFormat = (mod.SaveFormat?.JPEG ?? 'jpeg') as SaveFormat
      const alreadyOriented = inspectedRawDims?.alreadyOriented ?? (policy !== 'manual')
      const maxEdge = inspectedRawDims?.maxEdge ?? DEFAULT_SOURCE_JPEG_LIMITS.maxEdge
      const orientationActions = alreadyOriented ? [] : exifOrientationToManipulatorActions(orientation)

      const swapsAxes = !alreadyOriented && orientation >= 5 && orientation <= 8
      const baseOrientedW = inspectedRawDims
        ? (swapsAxes ? inspectedRawDims.height : inspectedRawDims.width)
        : targetWidth
      const baseOrientedH = inspectedRawDims
        ? (swapsAxes ? inspectedRawDims.width : inspectedRawDims.height)
        : targetHeight

      // Strictly NO UPSCALE: only invoke resize when target is smaller than oriented dimensions.
      const needsResize = targetWidth < baseOrientedW || targetHeight < baseOrientedH
      const safeTargetW = Math.min(targetWidth, baseOrientedW)
      const safeTargetH = Math.min(targetHeight, baseOrientedH)

      let savedUri = ''
      if (mod.ImageManipulator?.manipulate) {
        let context: ImageManipulatorContext | null = null
        let rendered: ImageRef | null = null
        try {
          context = mod.ImageManipulator.manipulate(sourceUri, { maxWidth: maxEdge, maxHeight: maxEdge })
          for (const action of orientationActions) {
            if ('rotate' in action) {
              context.rotate(action.rotate)
            } else {
              context.flip(action.flip)
            }
          }
          if (needsResize) {
            context.resize({ width: safeTargetW, height: safeTargetH })
          }
          rendered = await context.renderAsync()
          if (signal?.aborted) {
            throw new Error('Image encoding aborted')
          }
          const saved = await rendered.saveAsync({
            format: jpegFormat,
            compress: quality,
          })
          savedUri = saved.uri
        } finally {
          safeRelease(rendered)
          safeRelease(context)
        }
      } else if (mod.manipulateAsync) {
        const actions: Action[] = orientationActions.map((action): Action => {
          if ('rotate' in action) return { rotate: action.rotate }
          const flipVal = action.flip === 'horizontal'
            ? (mod.FlipType?.Horizontal ?? 'horizontal')
            : (mod.FlipType?.Vertical ?? 'vertical')
          return { flip: flipVal as FlipType }
        })
        if (needsResize) {
          actions.push({ resize: { width: safeTargetW, height: safeTargetH } })
        }
        const saved = await mod.manipulateAsync(sourceUri, actions, {
          format: jpegFormat,
          compress: quality,
        })
        savedUri = saved.uri
      } else {
        throw new Error('expo-image-manipulator unavailable')
      }

      if (!savedUri) {
        throw new Error('Converted JPEG URI missing')
      }
      if (signal?.aborted) {
        await cleanupTempFile(savedUri)
        throw new Error('Image encoding aborted')
      }
      try {
        const bytes = await readBytes(savedUri)
        if (signal?.aborted) {
          await cleanupTempFile(savedUri)
          throw new Error('Image encoding aborted')
        }
        return { bytes, tempFileUri: savedUri }
      } catch (error) {
        await cleanupTempFile(savedUri)
        throw error
      }
    },
  }
}
