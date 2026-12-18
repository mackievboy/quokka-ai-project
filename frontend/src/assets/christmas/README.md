# Trucksekwon Christmas Premium assets

This folder contains the seasonal presentation layer for the development and Mock UI.

- `backgrounds/`: ten high-resolution AI-generated backgrounds in PNG and WebP.
- `trucks/`: eight high-resolution AI-generated Mock truck/market objects in transparent PNG and WebP.
- `decorations/`: reusable SVG ornaments. React Native uses matching native `View` and icon components from `components/ChristmasDecor.tsx`, avoiding an SVG runtime dependency.
- Existing approved Truku assets stay in `assets/truku/christmas-approved/` and are not duplicated or modified here.

## Boundaries

- These assets may replace local Mock photography only.
- API image URLs and owner-uploaded images must remain untouched.
- General-theme assets remain in their existing paths.
- The application must preserve an explicit Mock label whenever a seasonal generated image is shown as sample content.

## Provenance

Raster assets were generated for this project with OpenAI image generation on 2026-12-09 from the approved Christmas Premium boards. They contain no imported stock photography, logo text, or third-party mascot. The project owner should still complete final brand, policy, and legal review before production distribution.

The reusable SVG ornaments were authored in-project from basic vector primitives and the approved palette.
