Browser-side voice activity detection for live mode, vendored so nothing loads from a CDN.

- bundle.min.js, vad.worklet.bundle.min.js, silero_vad_v5.onnx: @ricky0123/vad-web 0.0.31 (MIT), which runs the Silero VAD model (MIT).
- ort.min.js, ort-wasm-simd-threaded.jsep.*: onnxruntime-web 1.22.0 (MIT).

To update: npm install @ricky0123/vad-web onnxruntime-web@1.22.0 in a scratch folder and copy the same files.
If these files are missing or fail to load, live mode falls back to a plain volume threshold.
