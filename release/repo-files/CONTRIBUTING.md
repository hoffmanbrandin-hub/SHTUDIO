# Contributing

Thanks for helping! A few ground rules keep {NAME} small and fast:

- **Light first.** {NAME} is an animation tool for gameplay videos, not a video editor (CapCut and similar
  tools assemble the video). New features should fit that.
- **No new heavy dependencies.** {NAME} runs on numpy, OpenCV and Pillow (no scipy). Sounds and Scout
  use only the Python standard library.
- **Tests.** Run `python -m pytest -q` in the app you changed. Studio tests also need `pip install -r
  requirements-dev.txt` and `python -m playwright install chromium`. New behaviour comes with a test.
- **No game art, footage or paid fonts** in the repo. Only OFL- or Apache-licensed fonts, each listed in
  `studio/fonts/FONT-LICENSES.txt`.
- Bugs: open an issue with what you did, what you expected, and the app's console output.
