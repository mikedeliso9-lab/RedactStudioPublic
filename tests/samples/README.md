# Sample media for automatic quality checks

Put a small set of test files here (keep each under ~5 MB, clips under ~10 seconds):

- 5–10 photos with a known number of faces: one face, a group, tiny faces in the background, faces at an angle, a face partly covered.
- 3–5 "trap" photos with NO faces but things that fooled the detector before: animals, boots, patterned fabric.
- 2–3 short video clips: someone walking across frame, someone turning their head, a face leaving and re-entering.
- 1–2 photos straight off a phone (with GPS/EXIF metadata) to test metadata stripping.

Then list each one in `manifest.json` with the number of faces it really has. The tests read it.

Don't use photos of people who haven't agreed to it. These files stay in the private repo.
