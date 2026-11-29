Browser-side face and body detection for the camera feature, vendored so nothing loads from a CDN.

- vision_bundle.js, wasm/vision_wasm_internal.*: @mediapipe/tasks-vision 1.2.3 (Apache-2.0).
- The models (face_landmarker.task, pose_landmarker_lite.task) are not in git. The server downloads them once into voices/vision/ (see backend/features/vision/models.py) and serves them to the signed-in page.

To update: npm pack @mediapipe/tasks-vision in a scratch folder and copy vision_bundle.js and wasm/vision_wasm_internal.{js,wasm}.
